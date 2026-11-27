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

from .contest import Client, download
from .engine import evaluate
from .model import Model, token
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
    run = sub.add_parser("run", help="Run offline by default; writes results locally")
    run.add_argument("manifests", nargs="*", type=Path, default=[EXAMPLE])
    run.add_argument("--mode", choices=["local", "direct", "guided"], default="guided")
    models = run.add_mutually_exclusive_group()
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
        command.add_argument("--problem", help="A single official problem number")
    for command in (run, contest):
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
    model = Model(replay, live, args.requests)
    print(f"Run: {out}", flush=True)
    result = evaluate(
        manifests,
        out,
        args.runs / "cache",
        model,
        mode,
        args.budget,
        args.rounds,
        args.seed,
        outbox,
        tick,
    )
    print(json.dumps(result, ensure_ascii=False))
    return result


def main():
    args = options()
    if hasattr(args, "budget") and not (
        1 <= args.budget <= 10000 and 1 <= args.rounds <= 50 and args.requests >= 0
    ):
        raise ValueError(
            "Expected budget 1..10000, rounds 1..50 and non-negative requests"
        )
    if args.command == "run":
        result = run_engine(args, args.manifests)
        return 2 if result["skipped_tasks"] else 0
    data = args.data / args.stage
    client = Client(args.data)
    if args.command == "fetch":
        for manifest in download(client, data, args.problem):
            print(manifest)
        return 0
    team = hashlib.sha256(token().encode()).hexdigest()[:16]
    spool = data / "outbox" / team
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
                manifests = download(client, data, args.problem)
                skipped = run_engine(args, manifests, queue, tick)["skipped_tasks"]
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
