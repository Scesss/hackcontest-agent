"""Run local mathematical correctness experiments."""

import json
import shutil
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .contest import Client, numeric, save
from .diagnostics import explain_run
from .engine import evaluate
from .model import Model
from .outbox import progress_pairs
from .suite import load_suite, pack_checked


class ExperimentModel(Model):
    def supports_block_reviews(self, pair):
        # Long sources use one outline selection instead of one request per block.
        return False

    def ask(self, action, key, payload):
        if (
            action == "blocks"
            and self.budget - self.calls.total() == 1
            and not self.blocked
        ):
            routes = payload.get("review_routes", ())[:2]
            lines = [line for route in routes for line in route["lines"]]

            def distance(block):
                start, end = map(int, block["id"][1:].split("-"))
                return min(
                    (max(start - line, line - end, 0) for line in lines), default=0
                )

            selected = sorted(payload["blocks"], key=distance)[:3]
            return {
                "blocks": [block["id"] for block in selected],
                "purpose": "Preserve the last request for the functional hypothesis.",
            }
        return super().ask(action, key, payload)


def history(folder):
    attempts = Counter()
    routes = defaultdict(dict)
    stages = defaultdict(dict)
    repairs = {}
    for path in sorted(folder.glob("*/summary.json")):
        summary = json.loads(path.read_text())
        for key, count in summary["model_calls"].items():
            action, _, pair = key.partition(":")
            if action in ("timing", "hypothesis", "blocks"):
                attempts[pair] += count
        for line in (path.parent / "events.jsonl").read_text().splitlines():
            event = json.loads(line)
            pair, route = event.get("pair"), event.get("review_path")
            verdict = event.get("verdict")
            if pair and route and verdict in {"match", "already_checked", "no_case"}:
                # The branch and verdict suffice. The model generates fresh inputs.
                routes[pair].pop(route, None)
                routes[pair][route] = {"review_path": route, "verdict": verdict}
            if not pair:
                continue
            origin = event.get("origin")
            if origin in {"timing", "modular"} and verdict:
                stages[pair][origin] = {
                    k: event[k]
                    for k in (
                        "origin",
                        "verdict",
                        "reason",
                        "size_bytes",
                        "reference_seconds",
                        "seconds",
                        "python_digit_limit",
                    )
                    if k in event
                }
            reason = event.get("model_reason")
            if reason in {"truncated_response_json", "malformed_response_json"}:
                repairs[pair] = {"verdict": reason}
            elif event.get("event") == "proposal_feedback" and verdict in {
                "input_violates_grammar",
                "validator_rejected",
                "invalid_source_line",
                "invalid_hypothesis_shape",
            }:
                repairs[pair] = {"verdict": verdict}
            elif event.get("event") in {"hypothesis", "review_without_input"}:
                repairs.pop(pair, None)
    observations = {
        pair: [*stages[pair].values(), *list(routes[pair].values())[-6:]]
        for pair in stages.keys() | routes.keys()
    }
    for pair, repair in repairs.items():
        observations.setdefault(pair, []).append(repair)
    return attempts, observations


def prepare(root, target, accepted, attempts, problems=None):
    ranked = []
    for path in sorted(root.glob("*/problem.json")):
        manifest = json.loads(path.read_text())
        pid = numeric(manifest["id"])
        if problems is not None and pid not in problems:
            continue
        sources = path.parent.resolve()

        def source(name, problem=sources):
            relative = Path(name)
            original = (problem / relative).resolve(strict=True)
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or not original.is_relative_to(problem)
            ):
                raise ValueError(
                    "Experiment sources must stay in the problem directory"
                )
            return original

        def order(item, problem_id=pid):
            sid, name = item
            return attempts[f"{problem_id}-{sid}"], source(name).stat().st_size

        solutions = [
            (sid, name)
            for sid, name in manifest["solutions"].items()
            if f"{pid}-{sid}" not in accepted
        ]
        if not solutions:
            continue
        solutions.sort(key=order)
        manifest["solutions"] = dict(solutions)
        folder = target / pid
        folder.mkdir()
        names = {manifest["reference"], *manifest["solutions"].values()}
        names.update(
            manifest[key] for key in ("validator", "checker") if manifest.get(key)
        )
        for name in names:
            original = source(name)
            destination = folder / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, destination)
        local = folder / "problem.json"
        save(local, manifest)
        first_attempts, first_size = order(solutions[0])
        cost = first_size + len(manifest["statement"].encode())
        cost += source(manifest["reference"]).stat().st_size
        ranked.append((first_attempts, cost, local))
    return [path for _, _, path in sorted(ranked)]


def local_sweep(data, stage, runs, inputs):
    local_inputs = load_suite(inputs)
    if not local_inputs:
        raise ValueError(f"No suite inputs in {inputs}")
    folder = runs / "local-sweep"
    folder.mkdir(parents=True, exist_ok=True)
    accepted = progress_pairs(Client(data)("progress"))
    output = run_path(folder)
    timeouts = []
    with TemporaryDirectory(prefix="hc-sweep-", dir=folder) as directory:
        manifests = prepare(
            data / stage / "problems",
            Path(directory),
            accepted,
            Counter(),
            local_inputs,
        )
        if not manifests:
            return {"score": len(accepted), "pairs": 0, "archive": None}
        print(f"Run: {output}", flush=True)
        result = evaluate(
            manifests,
            output,
            runs / "cache",
            Model(budget=0),
            "local",
            0,
            1,
            27,
            timeout_records=timeouts,
            local_inputs=local_inputs,
        )
    if timeouts:
        save(runs / "tl-review" / f"{output.name}.json", timeouts)
    report = {
        "run": str(output),
        "score": len(accepted),
        "archive": pack_checked(output, result["found"]),
        "diagnostics": explain_run(output),
        **result,
    }
    save(output / "sweep.json", report)
    return report


def run_path(folder):
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    return folder / stamp


def correctness_experiment(data, stage, runs, requests):
    tasks = data / stage / "problems"
    if not any(tasks.glob("*/problem.json")):
        raise ValueError(f"No imported problem manifests in {tasks}")
    folder = runs / "experiments"
    folder.mkdir(parents=True, exist_ok=True)
    attempts, observations = history(folder)
    accepted = progress_pairs(Client(data)("progress"))
    output = run_path(folder)
    local_inputs = (
        load_suite(runs / "local-sweep" / "inputs") if stage == "online" else {}
    )
    with TemporaryDirectory(prefix="hc-correctness-", dir=folder) as directory:
        manifests = prepare(tasks, Path(directory), accepted, attempts)
        if not manifests:
            return {"score": len(accepted), "pairs": 0}
        print(f"Run: {output}", flush=True)
        timeouts = []
        model = ExperimentModel(live=True, budget=requests, functional_only=True)
        result = evaluate(
            manifests,
            output,
            runs / "cache",
            model,
            "guided",
            16,
            None if requests is None else 1,
            27,
            prior_observations=observations,
            timeout_records=timeouts,
            local_inputs=local_inputs,
        )
    if timeouts:
        save(runs / "tl-review" / f"{output.name}.json", timeouts)
    report = {
        "run": str(output),
        "score": len(accepted),
        "until_quota": requests is None,
        "model_stop": model.blocked,
        "parked_timeouts": len(timeouts),
        "archive": pack_checked(output, result["found"]),
        **result,
        "diagnostics": explain_run(output),
    }
    save(output / "experiment.json", report)
    return report
