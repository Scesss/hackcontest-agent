import hashlib
import json
import time
from decimal import Decimal, DecimalException
from itertools import zip_longest

from .contest import numeric, save, write
from .guidance import proposal
from .inputs import Grammar
from .model import MODEL, NoModelReply
from .sandbox import Program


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
    try:
        for x, text in zip(expected_values, right, strict=True):
            y = Decimal(text)
            if not y.is_finite() or abs(x - y) > max(absolute, relative * abs(x)):
                return False
        return True
    except DecimalException:
        return False


class Task:
    def __init__(self, manifest, cache):
        self.meta = json.loads(manifest.read_text())
        self.id = numeric(self.meta["id"])
        folder = manifest.parent.resolve()

        def source(name):
            file = (folder / name).resolve(strict=True)
            if not file.is_relative_to(folder):
                raise ValueError("Source path must stay in its problem directory")
            return file

        self.statement = self.meta["statement"]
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

    def prepare(self, model, log, shared=None):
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
                log("no_grammar", problem=self.id, detail=str(exc))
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
                self.grammar.valid(s) for s in self.samples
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
):
    if outbox is not None and (mode != "guided" or not model.live):
        raise ValueError("Competition submissions require live Qwen proposals")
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
                task = Task(manifest, cache)
                if any(t.id == task.id for t in tasks):
                    raise ValueError(f"Duplicate task {task.id}")
                task.prepare(
                    model if mode == "guided" and shared_specs is None else None,
                    log,
                    (shared_specs or {}).get(task.id),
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

        def check(task, data, origin, only=None, provenance=None):
            def feedback(verdict):
                if provenance:
                    pair = provenance["requested_for"]
                    detail = {
                        "verdict": verdict,
                        "input": data[:160].decode() if data else "",
                        "proposal": provenance["reply"],
                    }
                    task.history[pair.split("-")[1]].append(detail)
                    log("proposal_feedback", pair=pair, **detail)

            if not data or len(data) > 65536:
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
            elif data not in task.samples and not (
                not task.meta.get("validator_unavailable")
                and task.complete
                and task.grammar
                and task.grammar.valid(data)
            ):
                feedback("input_constraints_unconfirmed")
                return
            reference = task.reference.run(data, task.seconds)
            if reference.status != "ok":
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
                run = task.programs[sid].run(data, task.seconds)
                verdict = run.status
                if verdict == "timeout":
                    repeat = task.programs[sid].run(data, task.seconds)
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
                    "input": data.decode()[:160],
                    "expected": reference.output[:160],
                    "actual": run.output[:160],
                    "verdict": verdict,
                    "origin": origin,
                }
                task.history[sid].append(observation)
                log(
                    "run",
                    pair=pair,
                    digest=digest,
                    seconds=run.seconds,
                    detail=run.detail[:400],
                    **observation,
                )
                if verdict == "wrong_answer":
                    if outbox and (
                        not provenance or provenance["provider"] != "live-qwen"
                    ):
                        raise ValueError("A submission requires Qwen provenance")
                    if outbox and not outbox.add(pair, data, provenance):
                        continue
                    path = output / "cases" / (pair + ".in")
                    write(path, data)
                    found[pair] = {
                        "strategy": origin,
                        "proposal": provenance,
                        "elapsed": round(time.monotonic() - started, 4),
                        "sha256": digest,
                        "expected": reference.output,
                        "actual": run.output,
                    }
                    save(path.with_suffix(".json"), found[pair])
            if tick:
                tick()

        # First give every task its samples and one generated boundary before the rest of the sweep.
        if mode == "local":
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

        if mode != "local":
            for _ in range(1 if mode == "direct" else rounds):
                for slots in zip_longest(*(open_ids(task) for task in tasks)):
                    for task, sid in zip(tasks, slots, strict=True):
                        if sid is None or sid not in open_ids(task):
                            continue
                        pair = f"{task.id}-{sid}"
                        action = "direct" if mode == "direct" else "hypothesis"
                        try:
                            data, reply = proposal(task, sid, model, action, log)
                            provenance = {
                                "model": MODEL,
                                "provider": "live-qwen" if model.live else "replay",
                                "requested_for": pair,
                                "reply": reply,
                            }
                            check(
                                task,
                                data,
                                action,
                                sid if mode == "direct" else None,
                                provenance,
                            )
                        except (
                            NoModelReply,
                            KeyError,
                            ValueError,
                            TypeError,
                            AttributeError,
                        ) as exc:
                            log("model_skip", pair=pair, detail=str(exc))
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
