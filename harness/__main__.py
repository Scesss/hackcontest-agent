import argparse
import fcntl
import hashlib
import json
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .archive import load_archive
from .blocks import partition, review_units
from .contest import Client, download, numeric, save, write
from .diagnostics import explain_run, pair_id
from .engine import evaluate
from .enumeration import build_fibonacci_suite
from .model import Model, NoModelReply, token
from .outbox import Outbox
from .review_tree import decision_routes
from .source import read_model_source

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/max_subarray/problem.json"


@contextmanager
def exclusive(folder):
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".contest.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(
                "A contest worker is already active for this team and stage"
            ) from exc
        yield


def options():
    parser = argparse.ArgumentParser(
        description="Differential checks on contest solutions"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    suite = sub.add_parser(
        "fibonacci", help="Verify a generator in Docker and pack problem 9 query blocks"
    )
    generator = suite.add_mutually_exclusive_group(required=True)
    generator.add_argument("--source", type=Path, help="Use an existing generator")
    generator.add_argument(
        "--live", action="store_true", help="Ask Qwen to write the generator"
    )
    suite.add_argument("--out", type=Path, required=True)
    suite.add_argument("--max-bytes", type=int, default=1_000_000)
    blocks = sub.add_parser(
        "blocks", help="Show a source outline with original line numbers"
    )
    tree = sub.add_parser("review-tree", help="Show matching source review branches")
    tree.add_argument("source", type=Path)
    stress = sub.add_parser(
        "stress",
        help="Compare small cases against an independent brute-force oracle locally",
    )
    stress.add_argument("manifest", type=Path)
    stress.add_argument("--out", type=Path, required=True)
    stress.add_argument("--max-cases", type=int, default=32)
    stress.add_argument("--language", choices=["python", "cpp"], default="python")
    plan = stress.add_mutually_exclusive_group(required=True)
    plan.add_argument(
        "--source", type=Path, help="Use a saved Python or C++ oracle and generator"
    )
    plan.add_argument(
        "--live", action="store_true", help="Ask Qwen to write the oracle and generator"
    )
    blocks.add_argument("source", type=Path)
    blocks.add_argument(
        "--review-units",
        action="store_true",
        help="Show the units reviewed independently by Qwen",
    )
    run = sub.add_parser("run", help="Run offline by default; writes results locally")
    experiment = sub.add_parser(
        "experiment",
        help="Run local correctness experiments on open variants",
    )
    experiment.add_argument("--stage", choices=["online", "final"], default="online")
    experiment.add_argument("--data", type=Path, default=Path("contest-data"))
    experiment.add_argument("--runs", type=Path, default=Path("runs"))
    experiment_budget = experiment.add_mutually_exclusive_group()
    experiment_budget.add_argument("--requests", type=int, default=8)
    experiment_budget.add_argument(
        "--until-quota",
        action="store_true",
        help="Keep trying until the model quota stops the run",
    )
    sweep = sub.add_parser(
        "sweep", help="Check local input suites and pack confirmed wrong answers"
    )
    sweep.add_argument("--stage", choices=["online", "final"], default="online")
    sweep.add_argument("--data", type=Path, default=Path("contest-data"))
    sweep.add_argument("--runs", type=Path, default=Path("runs"))
    sweep.add_argument("--inputs", type=Path)
    explain = sub.add_parser("explain-run", help="Summarize an existing run offline")
    explain.add_argument("run_dir", type=Path)
    explain.add_argument("--pair", type=pair_id, metavar="PROBLEM-SOLUTION")
    bench = sub.add_parser(
        "bench", help="Compare local, single-request and guided modes"
    )
    run.add_argument("--mode", choices=["local", "direct", "guided"], default="guided")
    run.add_argument(
        "--boundary-first",
        action="store_true",
        help="Try numeric inputs at the task's upper bounds before guided review",
    )
    for command in (run, bench):
        command.add_argument("manifests", nargs="*", type=Path, default=[EXAMPLE])
        models = command.add_mutually_exclusive_group()
        models.add_argument("--replay", type=Path)
        models.add_argument("--live", action="store_true")
    contest = sub.add_parser(
        "contest",
        help="Fetch tasks, evaluate and automatically submit confirmed wrong answers",
    )
    for command in (run, contest):
        command.add_argument(
            "--until-confirmed",
            action="store_true",
            help="Keep trying open pairs in guided mode within the request budget",
        )
    sync = sub.add_parser(
        "fetch", help="Download the raw tasks and normalize their manifests"
    )
    resume = sub.add_parser(
        "resume", help="Process previously persisted submission batches"
    )
    for command in (contest, sync, resume):
        command.add_argument("--stage", choices=["online", "final"], required=True)
        command.add_argument("--data", type=Path, default=Path("contest-data"))
    for command in (contest, sync):
        command.add_argument(
            "--archive", type=Path, help="Official problems.zip from the team dashboard"
        )
        command.add_argument("--problem", help="A single official problem number")
    for command in (run, bench, contest):
        command.add_argument(
            "--dp-hints",
            action="store_true",
            help="Ask Qwen to trace DP transitions, including improvements to an existing state",
        )
        command.add_argument("--runs", type=Path, default=Path("runs"))
        command.add_argument(
            "--budget", type=int, default=16, help="Local cases per task (plus samples)"
        )
        command.add_argument(
            "--rounds", type=int, default=2, help="Model proposals per remaining pair"
        )
        command.add_argument(
            "--requests", type=int, default=120, help="Total model request budget"
        )
        command.add_argument("--seed", type=int, default=27)
    for command in (contest, resume):
        command.add_argument(
            "--wait",
            type=float,
            default=120,
            help="Seconds to poll the persisted outbox after running",
        )
    return parser.parse_args()


def run_engine(args, manifests, outbox=None, tick=None):
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    out = args.runs / stamp
    replay = getattr(args, "replay", None)
    live = getattr(args, "live", False) or args.command == "contest"
    mode = getattr(args, "mode", "guided")
    if mode == "local":
        live, replay = False, None
    elif not live and not replay and manifests == [EXAMPLE]:
        replay = EXAMPLE.with_name("responses.json")
    print(f"Run: {out}", flush=True)

    def execute(selected, folder, shared=None):
        model = Model(replay, live, args.requests, dp_hints=args.dp_hints)
        return evaluate(
            manifests,
            folder,
            args.runs / "cache",
            model,
            selected,
            args.budget,
            None if getattr(args, "until_confirmed", False) else args.rounds,
            args.seed,
            outbox,
            tick,
            shared_specs=shared,
            boundary_first=getattr(args, "boundary_first", False),
        )

    if args.command == "bench":
        prep = Model(replay, live, args.requests)
        shared = {}
        for manifest in manifests:
            task = json.loads(manifest.read_text())
            pid = str(task["id"])
            if "grammar" not in task:
                try:
                    shared[pid] = prep.ask(
                        "spec",
                        pid,
                        {
                            "statement": task["statement"],
                            "samples": task.get("samples", []),
                        },
                    )
                except NoModelReply as exc:
                    shared[pid] = {"complete": False, "reason": str(exc)}
        save(out / "preparation.json", shared)
        modes = {m: execute(m, out / m, shared) for m in ("local", "direct", "guided")}
        result = {
            "modes": modes,
            "preparation_calls": dict(prep.calls),
            "additional_vs_local": sorted(
                modes["guided"]["found"].keys() - modes["local"]["found"].keys()
            ),
            "skipped_tasks": {
                p: r
                for report in modes.values()
                for p, r in report["skipped_tasks"].items()
            },
        }
        save(out / "comparison.json", result)
    else:
        result = execute(mode, out)
    print(json.dumps(result, ensure_ascii=False))
    return result


def stress_command(args):
    from tempfile import TemporaryDirectory

    from .stress import run_stress

    if not 1 <= args.max_cases <= 64:
        raise ValueError("Choose 1 to 64 stress cases")
    if args.out.exists():
        raise ValueError("Use a new output directory for the stress report")
    if args.source is not None:
        report = run_stress(
            args.manifest, args.source, args.out, max_cases=args.max_cases
        )
    else:
        meta = json.loads(args.manifest.read_text())
        try:
            reply = Model(live=True, budget=1).ask(
                "stress_plan",
                numeric(meta["id"]),
                {
                    "statement": meta["statement"],
                    "language": args.language,
                    "max_cases": args.max_cases,
                },
            )
        except NoModelReply as exc:
            raise RuntimeError(str(exc)) from exc
        code = reply.get("source")
        if not isinstance(code, str) or not 0 < len(code.encode()) <= 16384:
            raise ValueError("Qwen must provide a source string of at most 16 KiB")
        name = "generator.py" if args.language == "python" else "generator.cpp"
        with TemporaryDirectory() as directory:
            source = Path(directory) / name
            source.write_text(code)
            report = run_stress(
                args.manifest, source, args.out, max_cases=args.max_cases
            )
            write(args.out / name, source.read_bytes())
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["checked_cases"] else 2


def main():
    args = options()
    if args.command == "sweep":
        from .experiments import local_sweep

        if args.stage == "final" and args.inputs is None:
            raise ValueError("Provide the final-stage input directory with --inputs")
        inputs = args.inputs or args.runs / "local-sweep" / "inputs"
        report = local_sweep(args.data, args.stage, args.runs, inputs)
        print(json.dumps(report, ensure_ascii=False))
        return 2 if report.get("skipped_tasks") else 0
    if args.command == "experiment":
        from .experiments import correctness_experiment

        requests = None if args.until_quota else args.requests
        if requests is not None and requests < 1:
            raise ValueError("Expected a positive experiment request budget")
        with exclusive(args.runs / "experiments"):
            report = correctness_experiment(args.data, args.stage, args.runs, requests)
        print(json.dumps(report, ensure_ascii=False))
        return 0
    if args.command == "stress":
        return stress_command(args)
    if args.command == "review-tree":
        print(
            json.dumps(
                decision_routes(
                    read_model_source(args.source), suffix=args.source.suffix.lower()
                ),
                indent=2,
            )
        )
        return 0
    if args.command == "explain-run":
        print(json.dumps(explain_run(args.run_dir, pair=args.pair), indent=2))
        return 0
    if args.command == "fibonacci":
        report = build_fibonacci_suite(args.source, args.out, args.max_bytes)
        print(f"{report['terms']} terms, {len(report['blocks'])} blocks in {args.out}")
        return 0
    if args.command == "blocks":
        source = read_model_source(args.source)
        units = (
            review_units(source, args.source.suffix)[0]
            if args.review_units
            else partition(source, args.source.suffix)
        )
        print(
            json.dumps(
                [b.describe() for b in units],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if hasattr(args, "budget") and not (
        1 <= args.budget <= 10000 and 1 <= args.rounds <= 50 and args.requests >= 0
    ):
        raise ValueError(
            "Expected budget 1..10000, rounds 1..50 and non-negative requests"
        )
    if args.command in {"run", "bench"}:
        result = run_engine(args, args.manifests)
        return 2 if result["skipped_tasks"] else 0
    data = args.data / args.stage
    client = None if args.command == "fetch" and args.archive else Client(args.data)

    def fetch_tasks():
        if args.archive:
            return load_archive(args.archive, data, args.problem)
        return download(client, data, args.problem)

    if args.command == "fetch":
        for manifest in fetch_tasks():
            print(manifest)
        return 2 if json.loads((data / "import-errors.json").read_text()) else 0
    team = hashlib.sha256(token().encode()).hexdigest()[:16]
    spool = data / "outbox-qwen" / team
    with exclusive(spool):
        queue = Outbox(spool / "state.sqlite", client)
        try:
            queue.refresh()
            next_try = 0.0

            def tick():
                nonlocal next_try
                if time.monotonic() < next_try:
                    return
                try:
                    queue.pump(spool)
                except (OSError, RuntimeError, TimeoutError) as exc:
                    print(f"Queue retained: {exc}", file=sys.stderr)
                    next_try = time.monotonic() + 30

            skipped = {}
            if args.command == "contest":
                manifests = fetch_tasks()
                skipped = json.loads((data / "import-errors.json").read_text())
                skipped.update(
                    run_engine(args, manifests, queue, tick)["skipped_tasks"]
                )
            tick()
            deadline = time.monotonic() + args.wait
            while queue.active() and time.monotonic() < deadline:
                time.sleep(min(2, max(0, deadline - time.monotonic())))
                tick()
            queue.refresh()
            print(
                json.dumps(
                    {
                        "outbox": queue.summary(),
                        "pending": queue.active(),
                        "spool": str(spool),
                    }
                )
            )
            return (
                2 if skipped or queue.active() or queue.summary().get("review") else 0
            )
        finally:
            queue.db.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(str(exc))
