import hashlib
import json
import re
import time
from collections import Counter
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal, DecimalException, Inexact
from itertools import count, zip_longest

from .baseline import BOUNDARY_KINDS, boundary_input
from .contest import numeric, save, statement_time_limit, write
from .guidance import proposal, timing_input_limit, timing_routes
from .inputs import EXPANDED_INPUT_BYTES, INPUT_BYTES, Grammar
from .model import FIBONACCI_DIGITS, MODEL, NoModelReply, is_fibonacci_task
from .probes import deterministic_cases, tool_applies
from .proposal_neighbors import proposal_neighbors
from .sandbox import Program
from .source import read_model_source
from .static_spec import infer_array_grammar, valid_static_array_layout
from .xor_probes import source_seed

MAX_COMPARISON_PRECISION = 65536
NONCANONICAL_OUTPUT = re.compile(
    r"\b(?:выведите\s+люб\w+\s+(?:ответ|решени\w*|раскраск\w*|пут\w*)|"
    r"при\s+проверк\w*\s+раскраск\w*|print\s+any\s+(?:valid\s+)?(?:answer|solution|coloring|path))\b",
    re.IGNORECASE,
)
CANONICAL_OUTPUT = re.compile(
    r"(?:выведите|напечатайте)\s+(?:результат\s+сортировки|отсортированн\w+\s+массив|"
    r"(?:ровно\s+)?одно\s+целое\s+число)|"
    r"(?:print|output)\s+(?:the\s+sorted\s+array|(?:exactly\s+)?one\s+integer)\b",
    re.IGNORECASE,
)


def canonical_output(statement):
    output = re.split(
        r"(?im)^#{1,6}[ \t]+(?:формат вывода|выходные данные|вывод|output(?: format)?)\s*$",
        statement,
        maxsplit=1,
    )
    if len(output) != 2:
        return False
    section = re.split(r"(?m)^#{1,6}\s+", output[1], maxsplit=1)[0]
    return bool(
        CANONICAL_OUTPUT.search(section) and not NONCANONICAL_OUTPUT.search(section)
    )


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
    if kind not in {"tokens", "float", "tokens_objective", "float_objective"}:
        return None
    left, right = expected.split(), actual.split()
    if kind.endswith("_objective"):
        if not left:
            return None
        left, right = left[:1], right[:1]
    if kind.startswith("tokens"):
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
    def __init__(self, manifest, cache, *, known_failure=False, unlimited_python=True):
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

        def program(path):
            return Program(path, cache, unlimited_python=unlimited_python)

        self.reference = program(self.reference_path)
        self.paths = {
            numeric(sid): source(name) for sid, name in self.meta["solutions"].items()
        }
        self.programs = {sid: program(path) for sid, path in self.paths.items()}
        self.validator = (
            program(source(self.meta["validator"]))
            if self.meta.get("validator")
            else None
        )
        self.learned_validation = False
        self.checker = (
            program(source(self.meta["checker"])) if self.meta.get("checker") else None
        )
        explicit_limit = self.meta.get("seconds", statement_time_limit(self.statement))
        self.official_limit = explicit_limit is not None
        self.seconds = float(explicit_limit if self.official_limit else 2)
        self.canonical_output = canonical_output(self.statement)
        self.rule = self.meta.get(
            "compare",
            {"kind": "tokens" if self.canonical_output else "checker_required"},
        )
        self.grammar = None
        self.complete = False
        self.seen = set()
        self.input_tools_used = set()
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
        self.static_grammar = "grammar" not in self.meta and infer_array_grammar(
            self.statement, self.samples
        )
        if self.static_grammar:
            self.meta.update(grammar=self.static_grammar, complete=True)

    def prepare(self, model, log, shared=None, *, expanded=False, refine=False):
        spec = shared if shared is not None else self.meta
        if "grammar" in spec and not refine:
            self._apply_spec(spec, log, expanded)
            return
        if model is None:
            log(
                "no_grammar",
                problem=self.id,
                detail="Preload a grammar for this baseline",
            )
            return
        request = {
            "statement": self.statement,
            "samples": [s.decode() for s in self.samples[:3]],
            "sample_outputs": [
                self.sample_answers.get(s, "") for s in self.samples[:3]
            ],
        }
        if refine:
            request["known_grammar"] = self.meta["grammar"]
        attempts = 2 if getattr(model, "iterative_review", False) else 1
        for attempt in range(attempts):
            try:
                spec = model.ask("spec", self.id, request)
            except NoModelReply as exc:
                log(
                    "no_grammar",
                    problem=self.id,
                    detail=str(exc),
                    model_reason=exc.reason,
                )
                if attempt + 1 < attempts and exc.reason in {
                    "truncated_response_json",
                    "malformed_response_json",
                    "invalid_response_shape",
                }:
                    request["schema_error"] = (
                        "Return one compact JSON object with a complete grammar and comparison"
                    )
                    continue
                return
            if refine:
                spec = {**spec, "grammar": self.meta["grammar"], "complete": True}
            if not (error := self._apply_spec(spec, log, expanded)):
                return
            request.update(schema_error=error, previous_spec=spec)

    def _apply_spec(self, spec, log, expanded):
        comparison_error = None
        if "compare" not in self.meta and not (self.checker or self.canonical_output):
            rule = spec.get("compare")
            allowed = {
                "tokens",
                "float",
                "checker_required",
                "tokens_objective",
                "float_objective",
            }
            if not isinstance(rule, dict) or rule.get("kind") not in allowed:
                comparison_error = "Invalid output comparison kind"
            elif rule["kind"] in {"tokens", "float"} and NONCANONICAL_OUTPUT.search(
                self.statement
            ):
                self.rule = {"kind": "checker_required"}
                comparison_error = "This task allows different witnesses, so comparing the entire output is unsound"
            elif rule["kind"].startswith("float") and compare(rule, "0", "0") is None:
                comparison_error = "Floating-point comparison requires finite non-negative abs and rel tolerances"
            else:
                self.rule = rule
        try:
            log(
                "input_rules",
                problem=self.id,
                grammar=spec["grammar"],
                compare=self.rule,
                complete=spec.get("complete"),
            )
            grammar = Grammar(spec["grammar"])
            accepts_samples = all(
                grammar.valid(s, expanded=expanded) for s in self.samples
            )
            if not self.complete or (spec.get("complete") is True and accepts_samples):
                self.grammar = grammar
                self.complete = spec.get("complete") is True and accepts_samples
            if spec.get("complete") is not True or not accepts_samples:
                log(
                    "partial_constraints",
                    problem=self.id,
                    reason=spec.get("reason", "Check task constraints and samples"),
                )
                return "Grammar must cover the stated constraints and accept the sample inputs"
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            log("unsupported_grammar", problem=self.id, detail=str(exc))
            return str(exc)
        if comparison_error:
            log("unsupported_comparison", problem=self.id, detail=comparison_error)
        return comparison_error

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
    deterministic_first=False,
    record_timeouts=False,
    unlimited_python=True,
    deadline=None,
    submit_runtime=False,
):
    if boundary_first and (mode != "guided" or outbox is not None):
        raise ValueError("Boundary-first requires a local guided run")
    if outbox is not None and (mode != "guided" or not model.live):
        raise ValueError(
            "Competition runs require guided mode with live Qwen configured"
        )
    if local_inputs and outbox is not None:
        raise ValueError("Explicit input suites require a local run")
    if deterministic_first and (mode == "direct" or local_inputs):
        raise ValueError("Deterministic first pass requires a local or guided run")
    if record_timeouts and outbox is not None:
        raise ValueError("Local timing evidence cannot enter the contest queue")
    if rounds is None and mode != "guided":
        raise ValueError("Continuing until confirmation requires guided mode")
    started = time.monotonic()

    def expired():
        return deadline is not None and time.monotonic() >= deadline

    output.mkdir(parents=True, exist_ok=False)
    found = {}
    skipped = {}
    compile_errors = {}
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
        deferred_specs = []
        for manifest in manifests:
            if expired():
                break
            try:
                task = Task(
                    manifest,
                    cache,
                    known_failure=outbox is not None,
                    unlimited_python=unlimited_python,
                )
                if any(t.id == task.id for t in tasks):
                    raise ValueError(f"Duplicate task {task.id}")
                if task.reference.error is not None:
                    raise ValueError(
                        f"Reference failed to compile: {task.reference.error.detail}"
                    )
                for sid, program in task.programs.items():
                    if program.error is not None:
                        pair = f"{task.id}-{sid}"
                        compile_errors[pair] = program.error.detail
                        log("compile_error", pair=pair, detail=program.error.detail)
                shared_spec = (shared_specs or {}).get(task.id)
                refine = (
                    task.static_grammar
                    and not task.canonical_output
                    and not ("compare" in task.meta or task.checker)
                )
                if (
                    deterministic_first
                    and mode == "guided"
                    and shared_spec is None
                    and ("grammar" not in task.meta or refine)
                ):
                    if refine:
                        task.prepare(None, log, expanded=True)
                    deferred_specs.append((task, bool(refine)))
                else:
                    task.prepare(
                        model if mode == "guided" and shared_spec is None else None,
                        log,
                        shared_spec,
                        expanded=boundary_first or deterministic_first,
                    )
                if prior_observations:
                    for sid in task.paths:
                        notes = prior_observations.get(f"{task.id}-{sid}", ())
                        task.history[sid].extend(notes)
                        task.seen.update(
                            (item["digest"], sid)
                            for item in notes
                            if item.get("verdict") == "match" and "digest" in item
                        )
                tasks.append(task)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                skipped[str(manifest)] = str(exc)
                log("unsupported_task", manifest=str(manifest), detail=str(exc))

        if compile_errors:
            save(output / "compile-errors.json", compile_errors)

        def open_ids(task):
            if expired():
                return []
            return [
                sid
                for sid in task.paths
                if f"{task.id}-{sid}" not in found
                and f"{task.id}-{sid}" not in compile_errors
                and not (outbox and outbox.known(f"{task.id}-{sid}"))
            ]

        def save_case(pair, data, origin, provenance, digest, reference, run, verdict):
            local_runtime_error = verdict == "runtime_error"
            runtime_diagnostic = outbox and verdict != "wrong_answer"
            if (
                outbox
                and not runtime_diagnostic
                and not outbox.add(pair, data, provenance)
            ):
                return
            folder = "runtime" if runtime_diagnostic else "cases"
            path = output / folder / (pair + ".in")
            record = {
                "strategy": origin,
                "proposal": provenance,
                "elapsed": round(time.monotonic() - started, 4),
                "sha256": digest,
                "expected": reference.output,
                "actual": run.output,
                "verdict": verdict,
            }
            if verdict == "repeated_timeout":
                record.update(
                    reference_seconds=reference.seconds, variant_seconds=run.seconds
                )
            if local_runtime_error:
                if path.exists():
                    return
                record.update(detail=run.detail, returncode=run.code)
            write(path, data)
            save(path.with_suffix(".json"), record)
            if folder == "cases":
                found[pair] = record
            log(
                "local_witness",
                pair=pair,
                digest=digest,
                verdict=verdict,
                origin=origin,
            )

        def check(task, data, origin, only=None, provenance=None):
            if expired():
                return
            if provenance and task.learned_validation:
                provenance = {**provenance, "input_validation": "model-validator"}
            elif provenance and task.static_grammar and task.validator is None:
                provenance = {**provenance, "input_validation": "static-array"}
            request = provenance or {}
            requested_for = request.get("requested_for")
            review_path = request.get("reply", {}).get("review_path")

            def feedback(verdict):
                if requested_for:
                    detail = {
                        "verdict": verdict,
                        "input": data[:640].decode(errors="replace")[:160]
                        if data
                        else "",
                        "proposal": provenance["reply"],
                    }
                    if origin == "timing":
                        detail["origin"] = origin
                    if isinstance(review_path, str):
                        detail["review_path"] = review_path
                    task.history[requested_for.split("-")[1]].append(detail)
                    log("proposal_feedback", pair=requested_for, **detail)

            probe = request.get("probe")
            expanded = origin in {"baseline", "timing", "suite"} or probe is not None
            if not data or len(data) > (
                timing_input_limit(task) if expanded else INPUT_BYTES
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
                if not task.grammar.valid(data, expanded=expanded) or (
                    task.static_grammar
                    and not valid_static_array_layout(task.static_grammar, data)
                ):
                    feedback("input_violates_grammar")
                    if origin == "baseline":
                        log("baseline_rejected", problem=task.id, kind=request["kind"])
                    return
            if probe:
                log(
                    "deterministic_input",
                    problem=task.id,
                    strategy=probe,
                    bytes=len(data),
                )
            limits = (
                {"output_limit": EXPANDED_INPUT_BYTES}
                if origin == "timing" or (expanded and len(data) > INPUT_BYTES)
                else {}
            )
            reference = task.reference.run(data, task.seconds, **limits)
            if reference.status != "ok":
                parked = reference.status == "timeout" and timeout_records is not None
                if parked:
                    timeout_records.append(
                        {"problem": task.id, "stage": "reference", "sha256": digest}
                    )
                if not parked or origin == "timing":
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
                if expired():
                    break
                task.seen.add((digest, sid))
                pair = f"{task.id}-{sid}"
                program = task.programs[sid]
                candidate_limits = limits
                run = program.run(data, task.seconds, **candidate_limits)
                can_submit_runtime = submit_runtime and outbox and bool(provenance)
                if run.status == "runtime_error":
                    if can_submit_runtime and run.code is not None and run.code > 0:
                        repeated = program.run(data, task.seconds, **candidate_limits)
                        if (
                            repeated.status == "runtime_error"
                            and repeated.code == run.code
                        ):
                            outbox.add(pair, data, provenance, fallback=True)
                    save_case(
                        pair,
                        data,
                        origin,
                        provenance,
                        digest,
                        reference,
                        run,
                        run.status,
                    )
                if (
                    origin == "timing"
                    and run.status == "runtime_error"
                    and program.path.suffix == ".py"
                    and "integer string conversion" in run.detail
                    and is_fibonacci_task(task.statement)
                ):
                    log(
                        "timing_parser_limit",
                        pair=pair,
                        digest=digest,
                        seconds=run.seconds,
                        detail=run.detail[:400],
                    )
                    candidate_limits = {
                        **limits,
                        "python_digit_limit": FIBONACCI_DIGITS + 1,
                    }
                    run = program.run(data, task.seconds, **candidate_limits)
                verdict = run.status
                parked = (
                    verdict == "timeout"
                    and timeout_records is not None
                    and origin != "timing"
                )
                if parked:
                    timeout_records.append(
                        {"pair": pair, "stage": "candidate", "sha256": digest}
                    )
                elif verdict == "timeout" and origin != "baseline":
                    test_timeout = (
                        can_submit_runtime
                        and task.official_limit
                        and reference.seconds <= task.seconds / 2
                    )
                    repeat_seconds = (
                        min(60, task.seconds * 1.25) if test_timeout else task.seconds
                    )
                    repeat = program.run(data, repeat_seconds, **candidate_limits)
                    verdict = (
                        "repeated_timeout"
                        if repeat.status == "timeout"
                        else "unstable_timeout"
                    )
                    if test_timeout and verdict == "repeated_timeout":
                        outbox.add(pair, data, provenance, fallback=True)
                        save_case(
                            pair,
                            data,
                            origin,
                            provenance,
                            digest,
                            reference,
                            repeat,
                            verdict,
                        )
                    if origin == "timing" and verdict == "repeated_timeout":
                        write(output / "timing" / (pair + ".in"), data)
                        if timeout_records is not None:
                            timeout_records.append(
                                {"pair": pair, "stage": "candidate", "sha256": digest}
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
                if probe:
                    observation["probe"] = probe
                    tool = request.get("reply", {}).get("params", {}).get("tool")
                    if tool:
                        observation["tool"] = tool
                if origin == "timing" or probe:
                    observation.update(
                        size_bytes=len(data),
                        reference_seconds=reference.seconds,
                        seconds=run.seconds,
                    )
                    if "python_digit_limit" in candidate_limits:
                        observation["python_digit_limit"] = candidate_limits[
                            "python_digit_limit"
                        ]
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
                confirmed_timeout = (
                    record_timeouts
                    and verdict == "repeated_timeout"
                    and reference.seconds <= task.seconds / 2
                )
                if (
                    verdict == "wrong_answer" or confirmed_timeout
                ) and "python_digit_limit" not in candidate_limits:
                    save_case(
                        pair, data, origin, provenance, digest, reference, run, verdict
                    )
            if tick:
                tick()

        if local_inputs is not None:
            for task in tasks:
                for data in local_inputs.get(task.id, ()):
                    if not open_ids(task):
                        break
                    check(task, data, "suite")

        if mode == "local" and local_inputs is None:
            for task in tasks:
                for sample in task.samples:
                    check(task, sample, "sample")
            if not deterministic_first:
                suites = {
                    task.id: iter(task.grammar.suite(seed, budget))
                    for task in tasks
                    if task.grammar and (task.complete or task.validator)
                }
                for _ in range(budget):
                    for task in tasks:
                        if task.id in suites and open_ids(task):
                            check(task, next(suites[task.id], None), "local")

        def seeds(task):
            if not tool_applies("xor_seeded_ties", task.grammar, task.statement):
                return ()
            return dict.fromkeys(
                seed
                for path in task.paths.values()
                if (seed := source_seed(read_model_source(path))) is not None
            )

        def run_deterministic(selected):
            probe_limit = budget
            probes = {
                task.id: deterministic_cases(
                    task.grammar,
                    limit=probe_limit,
                    max_bytes=timing_input_limit(task),
                    samples=task.samples,
                    statement=task.statement,
                    seeds=seeds(task),
                )
                for task in selected
                if task.validator or (task.grammar and task.complete)
            }
            for _ in range(probe_limit):
                for task in selected:
                    if task.id in probes and open_ids(task):
                        result = next(probes[task.id], None)
                        if result is not None:
                            strategy, data = result
                            check(
                                task,
                                data,
                                "deterministic",
                                provenance={
                                    "provider": "deterministic",
                                    "probe": strategy,
                                    "generated_for": task.id,
                                },
                            )

        if deterministic_first:
            log("search_phase", phase="deterministic")
            run_deterministic(tasks)
            remaining = sum(len(open_ids(task)) for task in tasks)
            if mode == "guided" and remaining:
                log("search_phase", phase="model", remaining=remaining)
            prepared = []
            for task, refine in deferred_specs:
                if not open_ids(task):
                    continue
                comparison_before = task.rule
                task.prepare(model, log, expanded=True, refine=refine)
                if refine and task.rule != comparison_before:
                    task.seen.clear()
                if (
                    task.validator is None
                    and not task.meta.get("validator_unavailable")
                    and not task.complete
                    and task.samples
                    and getattr(model, "iterative_review", False)
                    and not model.blocked
                ):
                    from .learned_validator import build_learned_validator

                    try:
                        value = model.ask(
                            "input_validator",
                            task.id,
                            {
                                "statement": task.statement,
                                "samples": [s.decode() for s in task.samples[:3]],
                            },
                        )
                        task.validator = build_learned_validator(
                            value.get("source"),
                            task.samples,
                            output / "validator",
                            cache,
                            seconds=task.seconds,
                            deadline=deadline,
                        )
                    except (
                        NoModelReply,
                        ValueError,
                        OSError,
                        TypeError,
                        RuntimeError,
                    ) as exc:
                        log(
                            "learned_validator_unavailable",
                            problem=task.id,
                            detail=str(exc),
                        )
                    if task.validator is not None:
                        task.learned_validation = True
                        task.grammar = None
                        log("learned_validator", problem=task.id)
                if task.validator or (task.grammar and task.complete):
                    prepared.append(task)
            run_deterministic(prepared)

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
            adaptive = getattr(model, "iterative_review", False)
            expanded_proposals = set()
            repeated_proposals = Counter()
            stalled = set()

            def check_literal(task, sid, data, action, provenance):
                before = len(task.history[sid])
                check(
                    task,
                    data,
                    action,
                    sid if action in {"direct", "timing"} else None,
                    provenance,
                )
                if (
                    not adaptive
                    or action != "hypothesis"
                    or not isinstance(data, bytes)
                    or sid not in open_ids(task)
                    or not any(
                        obs.get("verdict") in {"match", "already_checked"}
                        for obs in task.history[sid][before:]
                    )
                ):
                    return
                pair = f"{task.id}-{sid}"
                tokens = hashlib.sha256(b" ".join(data.split())).digest()
                repeated_proposals[pair, tokens] += 1
                if repeated_proposals[pair, tokens] >= 3:
                    stalled.add(pair)
                    log("search_stalled", pair=pair, reason="repeated_model_input")
                if (task.id, tokens) in expanded_proposals:
                    return
                expanded_proposals.add((task.id, tokens))
                for strategy, candidate in proposal_neighbors(
                    task.grammar, data, max_bytes=INPUT_BYTES
                ):
                    if not open_ids(task):
                        break
                    check(
                        task,
                        candidate,
                        action,
                        provenance={**provenance, "probe": f"near_qwen_{strategy}"},
                    )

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
                        if pair in stalled:
                            continue
                        action = "direct" if mode == "direct" else "hypothesis"
                        routes = ()
                        if (
                            mode == "guided"
                            and model.calls.total() < model.budget
                            and not model.blocked
                            and getattr(
                                model, "supports_timing_review", lambda _: False
                            )(pair)
                            and not any(
                                item.get("origin") == "timing"
                                for item in task.history[sid]
                            )
                        ):
                            routes = timing_routes(task, sid)
                            if routes:
                                action = "timing"
                        try:
                            reserve = (
                                sum(len(open_ids(other)) for other in tasks)
                                if deterministic_first and model.live
                                else 1
                            )
                            data, reply = proposal(
                                task,
                                sid,
                                model,
                                action,
                                log,
                                runtime_routes=routes,
                                review_reserve=reserve,
                            )
                            if data is None and reply.get("status") == "no_case":
                                if adaptive:
                                    repeated_proposals[pair, None] += 1
                                    if repeated_proposals[pair, None] >= 3:
                                        stalled.add(pair)
                                        log(
                                            "search_stalled",
                                            pair=pair,
                                            reason="repeated_no_case",
                                        )
                                continue
                            provenance = {
                                "model": MODEL,
                                "provider": "live-qwen" if model.live else "replay",
                                "requested_for": pair,
                                "reply": reply,
                            }
                            if task.reviews.get(sid):
                                provenance["block_reviews"] = dict(task.reviews[sid])
                            if isinstance(data, list):
                                for strategy, item in data:
                                    if not open_ids(task):
                                        break
                                    check(
                                        task,
                                        item,
                                        action,
                                        sid if action == "timing" else None,
                                        provenance={**provenance, "probe": strategy},
                                    )
                            elif isinstance(data, tuple):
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
                                check_literal(task, sid, data, action, provenance)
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
                            if action == "timing":
                                note = {
                                    "origin": action,
                                    "verdict": "timing_unavailable",
                                }
                                task.history[sid].append(note)
                                log("timing_unavailable", pair=pair, **note)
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
        "deadline_reached": expired(),
        "found": {p: r["strategy"] for p, r in found.items()},
        "skipped_tasks": skipped,
        "compile_errors": compile_errors,
    }
    save(output / "summary.json", result)
    return result
