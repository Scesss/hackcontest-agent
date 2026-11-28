import hashlib
import json
import time
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal, DecimalException, Inexact
from itertools import count, zip_longest

from .baseline import BOUNDARY_KINDS, boundary_input
from .contest import numeric, save, write
from .guidance import proposal
from .inputs import EXPANDED_INPUT_BYTES, INPUT_BYTES, Grammar
from .model import MODEL, NoModelReply
from .sandbox import Program

MAX_COMPARISON_PRECISION = 65536


def within_tolerance(expected, actual, absolute, relative):
    if expected == actual:
        return True
    if not absolute and not relative:
        return False

    values = [value for value in (expected, actual) if value]
    # Subtracting aligned coefficients may carry one digit. A product needs
    # at most the sum of the two coefficient lengths.
    difference_digits = (
        max(value.adjusted() for value in values)
        - min(value.as_tuple().exponent for value in values)
        + 2
    )
    product_digits = len(relative.as_tuple().digits) + len(expected.as_tuple().digits)
    precision = max(difference_digits, product_digits)
    # A short scientific-notation token can require many more digits than the
    # output itself. Leave extreme cases undecided instead of rounding them.
    if precision > MAX_COMPARISON_PRECISION:
        return None
    ctx = Context(prec=precision, Emin=MIN_EMIN, Emax=MAX_EMAX)
    ctx.traps[Inexact] = True
    try:
        difference = ctx.subtract(expected, actual).copy_abs()
        tolerance = max(absolute, ctx.multiply(relative, expected.copy_abs()))
        return difference <= tolerance
    except DecimalException:
        return None


def compare(rule, expected, actual):
    """True/False for a supported rule, otherwise None (undetermined)."""
    kind = rule.get("kind")
    if kind not in {"tokens", "float"}:
        return None
    left, right = expected.split(), actual.split()
    if kind == "tokens":
        return left == right
    try:
        absolute, relative = Decimal(str(rule["abs"])), Decimal(str(rule["rel"]))
        if any(not x.is_finite() or x < 0 for x in (absolute, relative)):
            return None
        expected_values = [Decimal(x) for x in left]
        if not all(x.is_finite() for x in expected_values):
            return None
    except (KeyError, DecimalException):
        return None
    if len(left) != len(right):
        return False
    verdict = True
    for x, text in zip(expected_values, right, strict=True):
        try:
            y = Decimal(text)
        except DecimalException:
            return False
        if not y.is_finite():
            return False
        accepted = within_tolerance(x, y, absolute, relative)
        if accepted is False:
            return False
        if accepted is None:
            verdict = None
    return verdict


class Task:
    def __init__(self, manifest, cache, *, known_failure=False):
        self.meta = json.loads(manifest.read_text())
        self.id = numeric(self.meta["id"])
        folder = manifest.parent.resolve()

        def source(name):
            file = (folder / name).resolve(strict=True)
            if not file.is_relative_to(folder):
                raise ValueError("Source path must stay in its problem directory")
            return file

        self.statement = self.meta["statement"]
        self.known_failure = known_failure
        self.reference_path = source(self.meta["reference"])
        self.reference = Program(self.reference_path, cache)
        self.paths = {
            numeric(sid): source(name) for sid, name in self.meta["solutions"].items()
        }
        self.programs = {sid: Program(path, cache) for sid, path in self.paths.items()}
        self.validator = (
            Program(source(self.meta["validator"]), cache)
            if self.meta.get("validator")
            else None
        )
        self.checker = (
            Program(source(self.meta["checker"]), cache)
            if self.meta.get("checker")
            else None
        )
        self.seconds = float(self.meta.get("seconds", 2))
        self.rule = self.meta.get("compare", {"kind": "checker_required"})
        self.grammar = None
        self.complete = False
        self.seen = set()
        self.focus = {}
        self.reviews = {}
        self.history = {sid: [] for sid in self.paths}
        self.hypotheses = {sid: set() for sid in self.paths}
        self.samples = []
        self.sample_answers = {}
        for item in self.meta.get("samples", []):
            value = item.get("input") if isinstance(item, dict) else item
            if not isinstance(value, str):
                raise TypeError(f"Unknown sample input for task {self.id}")
            self.samples.append(value.encode())
            if isinstance(item, dict) and isinstance(item.get("output"), str):
                self.sample_answers[value.encode()] = item["output"]

    def prepare(self, model, log, shared=None, *, expanded=False):
        spec = shared if shared is not None else self.meta
        if "grammar" not in spec:
            if model is None:
                log(
                    "no_grammar",
                    problem=self.id,
                    detail="Preload a grammar for this baseline",
                )
                return
            try:
                spec = model.ask(
                    "spec",
                    self.id,
                    {
                        "statement": self.statement,
                        "samples": [s.decode() for s in self.samples[:3]],
                    },
                )
            except NoModelReply as exc:
                log(
                    "no_grammar",
                    problem=self.id,
                    detail=str(exc),
                    model_reason=exc.reason,
                )
                return
        if "compare" not in self.meta and isinstance(spec.get("compare"), dict):
            self.rule = spec["compare"]
        try:
            log(
                "input_rules",
                problem=self.id,
                grammar=spec["grammar"],
                compare=self.rule,
                complete=spec.get("complete"),
            )
            self.grammar = Grammar(spec["grammar"])
            self.complete = spec.get("complete") is True
            if not self.complete or not all(
                self.grammar.valid(s, expanded=expanded) for s in self.samples
            ):
                self.complete = False
                log(
                    "partial_constraints",
                    problem=self.id,
                    reason=spec.get("reason", "Check task constraints and samples"),
                )
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            log("unsupported_grammar", problem=self.id, detail=str(exc))

    def same(self, data, expected, actual):
        if self.meta.get("checker_unavailable") and not self.checker:
            return None
        if self.checker:
            record = json.dumps(
                {"input": data.decode(), "reference": expected, "output": actual}
            ).encode()
            if self.meta.get("checker_protocol") == "files":
                result = self.checker.run(record, self.seconds, checker_files=True)
                if result.status == "ok":
                    return True
                if result.status == "runtime_error" and result.code in {1, 2}:
                    return False
                return None
            result = self.checker.run(record, self.seconds)
            if result.status == "ok" and result.output.strip() in {"OK", "WA"}:
                return result.output.strip() == "OK"
            return None
        return compare(self.rule, expected, actual)


def evaluate(
    manifests,
    output,
    cache,
    model,
    mode,
    budget,
    rounds,
    seed,
    outbox=None,
    tick=None,
    shared_specs=None,
    boundary_first=False,
    prior_observations=None,
    timeout_records=None,
    local_inputs=None,
):
    if boundary_first and (mode != "guided" or outbox is not None):
        raise ValueError("Boundary-first requires a local guided run")
    if outbox is not None and (mode != "guided" or not model.live):
        raise ValueError("Competition submissions require live Qwen proposals")
    if local_inputs and outbox is not None:
        raise ValueError("Explicit input suites require a local run")
    if rounds is None and mode != "guided":
        raise ValueError("Continuing until confirmation requires guided mode")
    started = time.monotonic()
    output.mkdir(parents=True, exist_ok=False)
    found = {}
    skipped = {}
    with (output / "events.jsonl").open("w", buffering=1) as stream:

        def log(event, **fields):
            stream.write(
                json.dumps(
                    {
                        "t": round(time.monotonic() - started, 4),
                        "event": event,
                        **fields,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

        tasks = []
        for manifest in manifests:
            try:
                task = Task(manifest, cache, known_failure=outbox is not None)
                if any(t.id == task.id for t in tasks):
                    raise ValueError(f"Duplicate task {task.id}")
                task.prepare(
                    model if mode == "guided" and shared_specs is None else None,
                    log,
                    (shared_specs or {}).get(task.id),
                    expanded=boundary_first,
                )
                if prior_observations:
                    for sid in task.paths:
                        task.history[sid].extend(
                            prior_observations.get(f"{task.id}-{sid}", ())
                        )
                tasks.append(task)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                skipped[str(manifest)] = str(exc)
                log("unsupported_task", manifest=str(manifest), detail=str(exc))

        def open_ids(task):
            return [
                sid
                for sid in task.paths
                if f"{task.id}-{sid}" not in found
                and not (outbox and outbox.known(f"{task.id}-{sid}"))
            ]

        def save_case(pair, data, origin, provenance, digest, reference, run):
            if outbox:
                if not provenance or provenance["provider"] != "live-qwen":
                    raise ValueError("A submission requires Qwen provenance")
                if not outbox.add(pair, data, provenance):
                    return
            path = output / "cases" / (pair + ".in")
            record = {
                "strategy": origin,
                "proposal": provenance,
                "elapsed": round(time.monotonic() - started, 4),
                "sha256": digest,
                "expected": reference.output,
                "actual": run.output,
                "verdict": "wrong_answer",
            }
            write(path, data)
            save(path.with_suffix(".json"), record)
            found[pair] = record
            log(
                "local_witness",
                pair=pair,
                digest=digest,
                verdict="wrong_answer",
                origin=origin,
            )

        def check(task, data, origin, only=None, provenance=None):
            request = provenance or {}
            requested_for = request.get("requested_for")
            review_path = request.get("reply", {}).get("review_path")

            def feedback(verdict):
                if requested_for:
                    detail = {
                        "verdict": verdict,
                        "input": data.decode(errors="replace")[:160] if data else "",
                        "proposal": provenance["reply"],
                    }
                    if isinstance(review_path, str):
                        detail["review_path"] = review_path
                    task.history[requested_for.split("-")[1]].append(detail)
                    log("proposal_feedback", pair=requested_for, **detail)

            expanded = origin == "baseline"
            if not data or len(data) > (
                EXPANDED_INPUT_BYTES if expanded else INPUT_BYTES
            ):
                feedback("invalid_or_repeated_proposal")
                return
            digest = hashlib.sha256(data).hexdigest()
            targets = [only] if only else open_ids(task)
            targets = [sid for sid in targets if (digest, sid) not in task.seen]
            if not targets:
                feedback("already_checked")
                return
            if task.validator:
                valid = task.validator.run(data, task.seconds)
                if valid.status != "ok":
                    feedback("validator_rejected")
                    log(
                        "validator_rejected",
                        problem=task.id,
                        status=valid.status,
                        digest=digest,
                    )
                    return
            elif data not in task.samples:
                if (
                    task.meta.get("validator_unavailable")
                    or not task.complete
                    or not task.grammar
                ):
                    feedback("input_constraints_unconfirmed")
                    return
                if not task.grammar.valid(data, expanded=expanded):
                    feedback("input_violates_grammar")
                    if origin == "baseline":
                        log("baseline_rejected", problem=task.id, kind=request["kind"])
                    return
            reference = task.reference.run(data, task.seconds)
            if reference.status != "ok":
                parked = reference.status == "timeout" and timeout_records is not None
                if parked:
                    timeout_records.append(
                        {"problem": task.id, "stage": "reference", "sha256": digest}
                    )
                if not parked:
                    feedback("reference_" + reference.status)
                log(
                    "reference_error",
                    problem=task.id,
                    status=reference.status,
                    detail=reference.detail,
                )
                return
            expected_sample = task.sample_answers.get(data)
            if (
                expected_sample is not None
                and task.same(data, expected_sample, reference.output) is False
            ):
                log("reference_sample_mismatch", problem=task.id, digest=digest)
                return
            if (
                task.checker
                and task.same(data, reference.output, reference.output) is not True
            ):
                log("checker_rejects_reference", problem=task.id, digest=digest)
                return
            for sid in targets:
                task.seen.add((digest, sid))
                pair = f"{task.id}-{sid}"
                program = task.programs[sid]
                run = program.run(data, task.seconds)
                verdict = run.status
                parked = verdict == "timeout" and timeout_records is not None
                if parked:
                    timeout_records.append(
                        {"pair": pair, "stage": "candidate", "sha256": digest}
                    )
                elif verdict == "timeout" and origin != "baseline":
                    repeat = program.run(data, task.seconds)
                    verdict = (
                        "repeated_timeout"
                        if repeat.status == "timeout"
                        else "unstable_timeout"
                    )
                if run.status == "ok":
                    same = task.same(data, reference.output, run.output)
                    verdict = {
                        True: "match",
                        False: "wrong_answer",
                        None: "unknown_checker",
                    }[same]
                observation = {
                    "input": "" if parked else data[:160].decode(errors="replace"),
                    "expected": reference.output[:160],
                    "actual": run.output[:160],
                    "verdict": verdict,
                    "origin": origin,
                }
                if isinstance(review_path, str) and requested_for == pair:
                    observation["review_path"] = review_path
                if origin != "suite":
                    task.history[sid].append(observation)
                log(
                    "run",
                    pair=pair,
                    digest=digest,
                    detail=run.detail[:400],
                    **{"seconds": run.seconds, **observation},
                )
                if verdict == "wrong_answer":
                    save_case(pair, data, origin, provenance, digest, reference, run)
            if tick:
                tick()

        if local_inputs is not None:
            for task in tasks:
                for data in local_inputs.get(task.id, ()):
                    if not open_ids(task):
                        break
                    check(task, data, "suite")

        # First give every task its samples and one generated boundary before the rest of the sweep.
        if mode == "local" and local_inputs is None:
            suites = {}
            for task in tasks:
                for sample in task.samples:
                    check(task, sample, "sample")
                suites[task.id] = (
                    iter(task.grammar.suite(seed, budget))
                    if task.grammar and (task.complete or task.validator)
                    else iter(())
                )
            for _ in range(budget):
                for task in tasks:
                    if open_ids(task):
                        check(task, next(suites[task.id], None), "local")

        if boundary_first:
            for task in tasks:
                if not open_ids(task):
                    continue
                if not task.complete or task.grammar is None:
                    log(
                        "baseline_skipped",
                        problem=task.id,
                        reason="unsupported_grammar",
                    )
                    continue
                checked = set()
                for kind in BOUNDARY_KINDS:
                    if not open_ids(task):
                        break
                    try:
                        data = boundary_input(task.grammar, kind)
                    except ValueError as exc:
                        log(
                            "baseline_skipped",
                            problem=task.id,
                            kind=kind,
                            reason=str(exc),
                        )
                        continue
                    digest = hashlib.sha256(data).digest()
                    if digest in checked:
                        continue
                    checked.add(digest)
                    log(
                        "baseline_case",
                        problem=task.id,
                        kind=kind,
                        size_bytes=len(data),
                    )
                    check(
                        task,
                        data,
                        "baseline",
                        provenance={"provider": "grammar", "kind": kind},
                    )

        if mode != "local":
            sweeps = (
                count() if rounds is None else range(1 if mode == "direct" else rounds)
            )
            for _ in sweeps:
                before = model.calls.total() if rounds is None else None
                for slots in zip_longest(*(open_ids(task) for task in tasks)):
                    for task, sid in zip(tasks, slots, strict=True):
                        if sid is None or sid not in open_ids(task):
                            continue
                        pair = f"{task.id}-{sid}"
                        action = "direct" if mode == "direct" else "hypothesis"
                        try:
                            data, reply = proposal(task, sid, model, action, log)
                            if data is None and reply.get("status") == "no_case":
                                continue
                            provenance = {
                                "model": MODEL,
                                "provider": "live-qwen" if model.live else "replay",
                                "requested_for": pair,
                                "reply": reply,
                            }
                            if task.reviews.get(sid):
                                provenance["block_reviews"] = dict(task.reviews[sid])
                            if isinstance(data, tuple):
                                for order, item in zip(
                                    ("a,b", "b,a", "a,a"), data, strict=True
                                ):
                                    if mode == "direct" and pair in found:
                                        break
                                    check(
                                        task,
                                        item,
                                        action,
                                        sid if mode == "direct" else None,
                                        {**provenance, "endpoint_order": order},
                                    )
                            else:
                                check(
                                    task,
                                    data,
                                    action,
                                    sid if action == "direct" else None,
                                    provenance,
                                )
                        except (
                            NoModelReply,
                            KeyError,
                            ValueError,
                            TypeError,
                            AttributeError,
                        ) as exc:
                            reason = (
                                exc.reason if isinstance(exc, NoModelReply) else None
                            )
                            if reason in {
                                "truncated_response_json",
                                "malformed_response_json",
                            }:
                                task.history[sid].append({"verdict": reason})
                            log(
                                "model_skip",
                                pair=pair,
                                detail=str(exc),
                                model_reason=reason,
                            )
                if rounds is None and (
                    model.blocked
                    or model.calls.total() == before
                    or model.calls.total() >= model.budget
                ):
                    break
    result = {
        "mode": mode,
        "seed": seed,
        "pairs": sum(len(t.paths) for t in tasks),
        "local_witnesses": len(found),
        "first_seconds": min((r["elapsed"] for r in found.values()), default=None),
        "model_requests": sum(model.calls.values()),
        "model_calls": dict(model.calls),
        "elapsed_seconds": round(time.monotonic() - started, 4),
        "found": {p: r["strategy"] for p, r in found.items()},
        "skipped_tasks": skipped,
    }
    save(output / "summary.json", result)
    return result
