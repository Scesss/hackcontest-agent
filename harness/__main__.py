import argparse
import fcntl
import hashlib
import json
import math
import sys
import time
import uuid
from contextlib import contextmanager, nullcontext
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
    run.add_argument(
        "--deterministic-first",
        action="store_true",
        help="Try bounded deterministic inputs in a local or guided run",
    )
    run.add_argument(
        "--record-timeouts",
        action="store_true",
        help="Record repeated local timeouts when the reference finishes",
    )
    run.add_argument(
        "--python-unlimited",
        action="store_true",
        default=True,
        help=argparse.SUPPRESS,
    )
    run.add_argument(
        "--functional-only",
        action="store_true",
        help="Spend Qwen requests on incorrect answers and skip timing analysis",
    )
    for command in (run, bench):
        command.add_argument("manifests", nargs="*", type=Path, default=[EXAMPLE])
        models = command.add_mutually_exclusive_group()
        models.add_argument("--replay", type=Path)
        models.add_argument("--live", action="store_true")
    contest = sub.add_parser(
        "contest",
        help="Check generated inputs first, then ask Qwen for remaining variants and submit confirmed wrong answers",
    )
    contest.add_argument("inputs", nargs="*", type=Path, metavar="TASK_OR_ZIP")
    contest.add_argument("--stage", choices=["online", "final"], default="final")
    contest.add_argument("--data", type=Path, default=Path("contest-data"))
    contest.add_argument(
        "--problem",
        type=numeric,
        action="append",
        help="Select a problem id; repeat to select several",
    )
    contest.add_argument("--jobs", type=int, default=3, help="Concurrent task workers")
    contest.add_argument(
        "--model-jobs", type=int, default=3, help="Concurrent Qwen requests per key"
    )
    contest.add_argument(
        "--time-limit", type=float, help="Shorten the 360/1800 second wall-clock limit"
    )
    contest.add_argument(
        "--dry-run",
        action="store_true",
        help="Use local tasks without opening the contest submission queue",
    )
    contest.add_argument(
        "--live", action="store_true", help="Enable Qwen explicitly in a dry run"
    )
    contest.add_argument(
        "--record-timeouts",
        action="store_true",
        help="Record repeated local timeouts in a dry run",
    )
    contest.add_argument(
        "--wa-only",
        action="store_true",
        help="Only enqueue wrong answers from this run",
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
    for command in (sync, resume):
        command.add_argument("--stage", choices=["online", "final"], required=True)
        command.add_argument("--data", type=Path, default=Path("contest-data"))
    for command in (contest, sync):
        command.add_argument(
            "--archive", type=Path, help="Official problems.zip from the team dashboard"
        )
    sync.add_argument(
        "--problem", type=numeric, help="A single official problem number"
    )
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
        functional_only = getattr(args, "functional_only", False)
        model = Model(
            replay,
            live,
            args.requests,
            dp_hints=args.dp_hints,
            functional_only=functional_only,
            timing_review=not functional_only,
        )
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
            deterministic_first=getattr(args, "deterministic_first", False)
            or (selected == "guided" and live and args.command in {"run", "contest"}),
            record_timeouts=getattr(args, "record_timeouts", False),
            unlimited_python=getattr(args, "python_unlimited", True),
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


def contest_command(args, started):
    from .competition import WorkerSettings, run_tasks
    from .contest_inputs import resolve_inputs

    if args.archive and args.inputs:
        raise ValueError("Pass the archive as either a positional input or --archive")
    inputs = args.inputs or ([args.archive] if args.archive else [])
    if args.dry_run and not inputs:
        raise ValueError("Dry runs require local tasks or an archive")
    if args.record_timeouts and not args.dry_run:
        raise ValueError("--record-timeouts is a local diagnostic; use --dry-run")
    if not 1 <= args.jobs <= 16 or not 1 <= args.model_jobs <= 16:
        raise ValueError("Expected task and model concurrency in 1..16")
    if args.requests > 100_000:
        raise ValueError("Expected a contest request budget of at most 100000")
    if args.time_limit is not None and not (
        math.isfinite(args.time_limit) and args.time_limit > 0
    ):
        raise ValueError("Expected a positive --time-limit in seconds")
    if not math.isfinite(args.wait) or args.wait < 0:
        raise ValueError("Expected a non-negative --wait in seconds")

    single_hint = len(set(args.problem or ())) == 1 or (
        len(inputs) == 1 and inputs[0].suffix.lower() == ".json"
    )
    limit = min(360 if single_hint else 1800, args.time_limit or 1800)
    deadline = started + limit
    stage = args.data / args.stage
    spool = (
        None
        if args.dry_run
        else stage / "outbox-qwen" / hashlib.sha256(token().encode()).hexdigest()[:16]
    )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    output = args.runs / stamp
    skipped = {}
    with exclusive(spool) if spool is not None else nullcontext():
        client = None if args.dry_run else Client(args.data, deadline=deadline)
        if inputs:
            manifests = resolve_inputs(inputs, stage, only=args.problem)
        else:
            manifests = download(client, stage, args.problem)
            skipped.update(json.loads((stage / "import-errors.json").read_text()))
        if not manifests:
            raise ValueError("No runnable contest tasks found")
        limit = min(limit, 360 if len(manifests) == 1 else 1800)
        deadline = started + limit
        if client is not None:
            client.deadline = deadline
        buffer = min(limit / 4, max(2, min(45, args.wait)))
        search_deadline = deadline - buffer
        live = not args.dry_run or args.live
        settings = WorkerSettings(
            jobs=min(args.jobs, len(manifests)),
            model_jobs=min(args.model_jobs, args.jobs, len(manifests)),
            requests=args.requests if live else 0,
            probes=args.budget,
            rounds=None if args.until_confirmed else args.rounds,
            seed=args.seed,
            live=live,
            dp_hints=args.dp_hints,
            record_timeouts=args.record_timeouts,
            submit_runtime=not args.wa_only and not args.dry_run,
        )
        queue = Outbox(spool / "state.sqlite", client) if spool is not None else None
        next_tick = 0.0
        search_finished = False

        def tick():
            nonlocal next_tick
            now = time.monotonic()
            if now >= deadline or now < next_tick:
                return
            if search_finished and settings.submit_runtime:
                queue.promote_fallbacks()
            if not queue.active():
                return
            next_tick = now + 0.5
            try:
                queue.pump(spool)
            except (OSError, RuntimeError, ValueError) as exc:
                print(f"Queue retained: {exc}", file=sys.stderr)
                next_tick = now + 5

        def refresh():
            if time.monotonic() >= deadline:
                return
            try:
                queue.refresh()
            except (OSError, RuntimeError, ValueError) as exc:
                print(f"Queue retained: {exc}", file=sys.stderr)

        try:
            if queue is not None:
                refresh()
            print(f"Run: {output}", flush=True)
            result = run_tasks(
                manifests,
                output,
                args.runs / "cache",
                settings,
                search_deadline,
                deadline,
                queue=queue,
                tick=tick if queue is not None else None,
            )
            pending = False
            if queue is not None:
                search_finished = True
                poll_until = min(deadline, time.monotonic() + args.wait)
                next_tick = 0.0
                tick()
                while queue.active() and time.monotonic() < poll_until:
                    time.sleep(max(0, min(0.5, poll_until - time.monotonic())))
                    tick()
                refresh()
                pending = queue.active()
                result.update(outbox=queue.summary(), pending=pending, spool=str(spool))
            result.update(
                wall_seconds=round(time.monotonic() - started, 4),
                time_limit_seconds=limit,
                skipped_tasks={**skipped, **result["skipped_tasks"]},
            )
            save(output / "summary.json", result)
            print(json.dumps(result, ensure_ascii=False))
            return (
                2
                if result["skipped_tasks"]
                or result["deadline_reached"]
                or pending
                or result.get("outbox", {}).get("review")
                else 0
            )
        finally:
            if queue is not None:
                queue.db.close()


def main():
    started = time.monotonic()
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
    if args.command == "contest":
        return contest_command(args, started)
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
                queue.promote_fallbacks()
                try:
                    queue.pump(spool)
                except (OSError, RuntimeError, TimeoutError) as exc:
                    print(f"Queue retained: {exc}", file=sys.stderr)
                    next_try = time.monotonic() + 30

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
            return 2 if queue.active() or queue.summary().get("review") else 0
        finally:
            queue.db.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(str(exc))
