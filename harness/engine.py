import hashlib
import json
import time
from decimal import Decimal, DecimalException

from .contest import numeric, save, write
from .inputs import Grammar
from .model import NoModelReply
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
        self.history = {sid: [] for sid in self.paths}
        self.hypotheses = {sid: set() for sid in self.paths}
        self.samples = []
        for item in self.meta.get("samples", []):
            value = item.get("input") if isinstance(item, dict) else item
            if not isinstance(value, str):
                raise TypeError(f"Unknown sample input for task {self.id}")
            self.samples.append(value.encode())

    def prepare(self, model, log):
        spec = self.meta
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
        if self.checker:
            record = json.dumps(
                {"input": data.decode(), "reference": expected, "output": actual}
            ).encode()
            result = self.checker.run(record, self.seconds)
            if result.status == "ok" and result.output.strip() in {"OK", "WA"}:
                return result.output.strip() == "OK"
            return None
        return compare(self.rule, expected, actual)


def evaluate(
    manifests, output, cache, model, mode, budget, rounds, seed, outbox=None, tick=None
):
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
                task.prepare(model if mode == "guided" else None, log)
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

        def check(task, data, origin, only=None):
            if data is None or not data or len(data) > 65536:
                return
            digest = hashlib.sha256(data).hexdigest()
            targets = [only] if only else open_ids(task)
            targets = [sid for sid in targets if (digest, sid) not in task.seen]
            if not targets:
                return
            if task.validator:
                valid = task.validator.run(data, task.seconds)
                if valid.status != "ok":
                    log(
                        "validator_rejected",
                        problem=task.id,
                        status=valid.status,
                        digest=digest,
                    )
                    return
            elif data not in task.samples and not (
                task.complete and task.grammar and task.grammar.valid(data)
            ):
                return
            reference = task.reference.run(data, task.seconds)
            if reference.status != "ok":
                log(
                    "reference_error",
                    problem=task.id,
                    status=reference.status,
                    detail=reference.detail,
                )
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
                    if outbox and not outbox.add(pair, data):
                        continue
                    path = output / "cases" / (pair + ".in")
                    write(path, data)
                    found[pair] = {
                        "strategy": origin,
                        "elapsed": round(time.monotonic() - started, 4),
                        "sha256": digest,
                        "expected": reference.output,
                        "actual": run.output,
                    }
                    save(path.with_suffix(".json"), found[pair])
            if tick:
                tick()

        # First give every task its samples and one generated boundary before the rest of the sweep.
        if mode != "direct":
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
                for task in tasks:
                    for sid in list(open_ids(task)):
                        if sid not in open_ids(task):
                            continue
                        pair = f"{task.id}-{sid}"
                        action = "direct" if mode == "direct" else "hypothesis"
                        payload = {
                            "statement": task.statement,
                            "grammar": task.grammar.spec if task.grammar else None,
                            "reference": task.reference_path.read_text(),
                            "candidate": "\n".join(
                                f"{i}: {line}"
                                for i, line in enumerate(
                                    task.paths[sid].read_text().splitlines(), 1
                                )
                            ),
                            "observations": task.history[sid][-6:],
                            "prior_hypotheses": sorted(task.hypotheses[sid]),
                        }
                        try:
                            reply = model.ask(action, pair, payload)
                            if action == "direct":
                                data = reply["input"].encode()
                            else:
                                explanation = reply["hypothesis"].strip()
                                line = reply["line"]
                                if (
                                    not explanation
                                    or not 1
                                    <= line
                                    <= len(payload["candidate"].splitlines())
                                    or not reply["prediction"].strip()
                                ):
                                    raise ValueError(
                                        "Missing line, hypothesis or prediction"
                                    )
                                if explanation in task.hypotheses[sid]:
                                    continue
                                task.hypotheses[sid].add(explanation)
                                log("hypothesis", pair=pair, reply=reply)
                                if not task.grammar:
                                    continue
                                params = reply["params"]
                                data = task.grammar.case(
                                    params["size"],
                                    params["style"],
                                    params.get("seed", seed),
                                    params.get("cases"),
                                )
                            check(task, data, action, sid if mode == "direct" else None)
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
