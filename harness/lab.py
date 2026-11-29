"""Run local algorithm regression passes without sharing state across datasets."""

import argparse
import json
from collections import defaultdict, deque
from pathlib import Path
from tempfile import TemporaryDirectory

from .contest import save
from .engine import evaluate
from .experiments import ExperimentModel, history, prepare, run_path
from .inputs import EXPANDED_INPUT_BYTES
from .suite import load_suite


def inventory(dataset):
    return {
        f"{task['id']}-{sid}"
        for path in dataset.glob("*/problem.json")
        for task in (json.loads(path.read_text()),)
        for sid in task["solutions"]
    }


def found_cases(folder, pairs):
    cases = {}
    for path in sorted(folder.glob("*/cases/*.json")):
        if path.stem not in pairs or not path.with_suffix(".in").is_file():
            continue
        record = json.loads(path.read_text())
        if (
            record["verdict"] == "runtime_error"
            and "integer string conversion" in record.get("detail", "").lower()
        ):
            continue
        if record["verdict"] in {"wrong_answer", "runtime_error", "repeated_timeout"}:
            current = cases.get(path.stem)
            if current is None or (
                record["verdict"] == "wrong_answer"
                and current["verdict"] != "wrong_answer"
            ):
                cases[path.stem] = {
                    "case": str(path.with_suffix(".in")),
                    **{field: record[field] for field in ("strategy", "verdict")},
                }
    return cases


def previous_run_data(folder):
    matches = defaultdict(lambda: deque(maxlen=4))
    specs = {}
    keys = ("digest", "input", "verdict", "probe", "tool", "review_path")
    for path in sorted(folder.glob("*/events.jsonl")):
        completed_specs = {}
        for line in path.read_text().splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("event")
            if (
                kind == "run"
                and event.get("verdict") == "match"
                and event.get("origin") in {"hypothesis", "direct"}
            ):
                matches[event["pair"]].append(
                    {key: event[key] for key in keys if key in event}
                )
            elif kind == "input_rules" and event.get("complete"):
                completed_specs[event["problem"]] = {
                    key: event[key] for key in ("grammar", "compare", "complete")
                }
            elif kind in {"partial_constraints", "unsupported_grammar"}:
                completed_specs.pop(event["problem"], None)
        specs.update(completed_specs)
    return matches, specs


def run_pass(args):
    pairs = inventory(args.dataset)
    if not pairs:
        raise ValueError(f"No problem manifests in {args.dataset}")
    args.out.mkdir(parents=True, exist_ok=True)
    found = found_cases(args.out, pairs)
    model = ExperimentModel(
        live=args.live,
        budget=args.requests if args.live else 0,
        functional_only=not args.record_timeouts,
        timing_review=args.record_timeouts,
    )
    if args.inputs:
        inputs = load_suite(args.inputs, max_bytes=EXPANDED_INPUT_BYTES)
        if not inputs:
            raise ValueError(f"No inputs in {args.inputs}")
    else:
        inputs = None
    run = None
    result = {}
    if pairs - found.keys():
        attempts, observations = history(args.out)
        prior_specs = None
        if args.live:
            checked_inputs, prior_specs = previous_run_data(args.out)
            for pair, matches in checked_inputs.items():
                observations[pair] = [*matches, *observations.get(pair, ())]
        with TemporaryDirectory(prefix="hc-lab-", dir=args.out) as folder:
            manifests = prepare(
                args.dataset,
                Path(folder),
                found,
                attempts,
                inputs.keys() if inputs else None,
            )
            if manifests:
                run = run_path(args.out)
                print(f"Run: {run}", flush=True)
                result = evaluate(
                    manifests,
                    run,
                    args.cache,
                    model,
                    "guided" if args.live else "local",
                    args.budget,
                    args.rounds,
                    args.seed,
                    shared_specs=prior_specs,
                    prior_observations=observations,
                    local_inputs=inputs,
                    deterministic_first=not (args.live or args.sampled or inputs),
                    record_timeouts=args.record_timeouts,
                    unlimited_python=args.python_unlimited,
                )
    merged = found_cases(args.out, pairs)
    report = {
        "dataset": str(args.dataset),
        "pairs": len(pairs),
        "confirmed": len(merged),
        "new": sorted(merged.keys() - found.keys()),
        "remaining": sorted(pairs - merged.keys()),
        "cases": merged,
        "run": str(run) if run else None,
        "requests": model.calls.total(),
        "model_stop": model.blocked,
    }
    if run:
        save(run / "lab.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}), flush=True)
    save(args.out / "latest.json", report)
    if result.get("skipped_tasks"):
        print(json.dumps({"skipped_tasks": result["skipped_tasks"]}), flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="Directory containing task folders")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("runs/cache"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true")
    mode.add_argument(
        "--sampled", action="store_true", help="Use the existing local sampler"
    )
    mode.add_argument("--inputs", type=Path, help="Replay a local input suite")
    parser.add_argument("--budget", type=int, default=24)
    parser.add_argument("--requests", type=int, default=8)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--seed", type=int, default=27)
    parser.add_argument(
        "--record-timeouts",
        action="store_true",
        help="Record repeatable local timeouts with a fast reference",
    )
    parser.add_argument(
        "--python-unlimited",
        action="store_true",
        default=True,
        help="Disable the Python decimal conversion cap in local runs",
    )
    args = parser.parse_args()
    if args.budget < 1 or args.requests < 1 or args.rounds < 1:
        parser.error("Budgets and rounds must be positive")
    return run_pass(args)


if __name__ == "__main__":
    raise SystemExit(main())
