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
from .blocks import partition
from .contest import Client, download, save
from .engine import evaluate
from .model import Model, NoModelReply, token
from .outbox import Outbox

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
    blocks = sub.add_parser(
        "blocks", help="Show a source outline with original line numbers"
    )
    blocks.add_argument("source", type=Path)
    run = sub.add_parser("run", help="Run offline by default; writes results locally")
    bench = sub.add_parser(
        "bench", help="Compare local, single-request and guided modes"
    )
    run.add_argument("--mode", choices=["local", "direct", "guided"], default="guided")
    for command in (run, bench):
        command.add_argument("manifests", nargs="*", type=Path, default=[EXAMPLE])
        models = command.add_mutually_exclusive_group()
        models.add_argument("--replay", type=Path)
        models.add_argument("--live", action="store_true")
    contest = sub.add_parser(
        "contest",
        help="Fetch tasks, evaluate and automatically submit confirmed wrong answers",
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
        model = Model(replay, live, args.requests)
        return evaluate(
            manifests,
            folder,
            args.runs / "cache",
            model,
            selected,
            args.budget,
            args.rounds,
            args.seed,
            outbox,
            tick,
            shared_specs=shared,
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


def main():
    args = options()
    if args.command == "blocks":
        print(
            json.dumps(
                [
                    b.describe()
                    for b in partition(args.source.read_text(), args.source.suffix)
                ],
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
