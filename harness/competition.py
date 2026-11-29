"""Run independent task workers with a shared Qwen budget and one upload owner."""

import json
import multiprocessing
import os
import signal
import sqlite3
import time
from collections import Counter, deque
from contextlib import closing
from dataclasses import dataclass
from multiprocessing.connection import wait

from .contest import numeric, save
from .engine import evaluate
from .model import Model
from .outbox import Outbox
from .sandbox import WORKER_RUN_ID_ENV, cleanup_worker_containers


@dataclass(frozen=True)
class WorkerSettings:
    jobs: int
    model_jobs: int
    requests: int
    probes: int
    rounds: int | None
    seed: int
    live: bool
    dp_hints: bool = False
    record_timeouts: bool = False
    submit_runtime: bool = False


def _claim_request(db, problem):
    with db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute(
            "UPDATE quota SET remaining=remaining-1 WHERE remaining > "
            "(SELECT COALESCE(SUM(remaining),0) FROM reservations WHERE problem<>?)",
            (problem,),
        ).rowcount
        if changed:
            db.execute(
                "UPDATE reservations SET remaining=remaining-1 WHERE problem=? AND remaining>0",
                (problem,),
            )
    return bool(changed)


def _run_task(manifest, output, cache, database, settings, quota, deadline):
    os.setsid()
    os.environ[WORKER_RUN_ID_ENV] = output.parent.name
    queue = Outbox(database, None) if database is not None else None
    try:
        with closing(sqlite3.connect(quota, timeout=1, isolation_level=None)) as db:
            model = Model(
                live=settings.live,
                budget=settings.requests,
                dp_hints=settings.dp_hints,
                functional_only=True,
                timing_review=False,
                parallelism=settings.model_jobs,
                deadline=deadline,
                claim_request=lambda: _claim_request(db, output.name),
                block_review_limit=1,
                iterative_review=True,
            )
            evaluate(
                [manifest],
                output,
                cache,
                model,
                "guided" if settings.live else "local",
                settings.probes,
                settings.rounds if settings.live else 1,
                settings.seed,
                outbox=queue,
                deterministic_first=True,
                record_timeouts=settings.record_timeouts,
                deadline=deadline,
                submit_runtime=settings.submit_runtime,
            )
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        save(output / "worker-error.json", {"error": str(exc)})
        raise SystemExit(2) from None
    finally:
        if queue is not None:
            queue.db.close()


def _signal_group(process, signum):
    try:
        os.killpg(process.pid, signum)
    except ProcessLookupError:
        if process.is_alive():
            if signum == signal.SIGKILL:
                process.kill()
            else:
                process.terminate()


def _stop_workers(workers, deadline):
    for process in workers:
        if process.is_alive():
            _signal_group(process, signal.SIGTERM)
    until = min(deadline, time.monotonic() + 0.3)
    for process in workers:
        process.join(max(0, until - time.monotonic()))
    for process in workers:
        if process.is_alive():
            _signal_group(process, signal.SIGKILL)
    for process in workers:
        process.join(min(0.1, max(0, deadline - time.monotonic())))
        if process.exitcode is not None:
            process.close()


def run_tasks(
    manifests,
    output,
    cache,
    settings,
    search_deadline,
    deadline,
    *,
    queue=None,
    tick=None,
):
    """Keep local verification and model history separate for each task."""
    started = time.monotonic()
    output.mkdir(parents=True, exist_ok=False)
    context = multiprocessing.get_context("spawn")
    quota = output / "request-budget.sqlite"
    database = queue.database if queue is not None else None
    pending = deque()
    known = 0
    task_ids = set()
    for manifest in manifests:
        task = json.loads(manifest.read_text())
        problem = numeric(task["id"])
        if problem in task_ids:
            raise ValueError(f"Duplicate problem id {problem}")
        task_ids.add(problem)
        pairs = [f"{problem}-{numeric(sid)}" for sid in task["solutions"]]
        resolved = sum(bool(queue and queue.known(pair)) for pair in pairs)
        known += resolved
        if resolved < len(pairs):
            pending.append((problem, manifest))
    with closing(sqlite3.connect(quota, isolation_level=None)) as db:
        db.execute("CREATE TABLE quota (remaining INTEGER NOT NULL)")
        db.execute("INSERT INTO quota VALUES (?)", (settings.requests,))
        db.execute(
            "CREATE TABLE reservations (problem TEXT PRIMARY KEY, remaining INTEGER NOT NULL)"
        )
        if pending:
            share = min(2, settings.requests // len(pending))
            db.executemany(
                "INSERT INTO reservations VALUES (?,?)",
                ((pid, share) for pid, _ in pending),
            )

    active = {}
    exits = {}
    try:
        while pending or active:
            for problem, process in list(active.items()):
                if process.exitcode is not None:
                    exits[problem] = process.exitcode
                    process.close()
                    del active[problem]
                    with closing(
                        sqlite3.connect(quota, timeout=1, isolation_level=None)
                    ) as db:
                        db.execute(
                            "DELETE FROM reservations WHERE problem=?", (problem,)
                        )
            if time.monotonic() >= search_deadline:
                break
            while pending and len(active) < settings.jobs:
                problem, manifest = pending.popleft()
                process = context.Process(
                    target=_run_task,
                    args=(
                        manifest,
                        output / problem,
                        cache,
                        database,
                        settings,
                        quota,
                        search_deadline,
                    ),
                )
                process.start()
                active[problem] = process
            if tick is not None:
                tick()
            if active:
                wait(
                    [process.sentinel for process in active.values()],
                    timeout=max(0, min(0.2, search_deadline - time.monotonic())),
                )
    finally:
        _stop_workers(list(active.values()), deadline)
        if active or any(exits.values()):
            cleanup_worker_containers(output.name, min(deadline, time.monotonic() + 1))

    found = {}
    skipped = {}
    compile_errors = {}
    verdicts = Counter()
    unfinished = {*active, *(pid for pid, _ in pending)}
    for problem in sorted(task_ids, key=int):
        folder = output / problem
        summary = folder / "summary.json"
        if summary.exists():
            report = json.loads(summary.read_text())
            skipped.update(report["skipped_tasks"])
            compile_errors.update(report["compile_errors"])
            if report["deadline_reached"]:
                unfinished.add(problem)
        elif (partial := folder / "compile-errors.json").exists():
            compile_errors.update(json.loads(partial.read_text()))
        error = folder / "worker-error.json"
        if error.exists():
            skipped[problem] = json.loads(error.read_text())["error"]
        elif exits.get(problem, 0):
            skipped[problem] = f"Worker exited with status {exits[problem]}"
        for proof in (folder / "cases").glob("*.json"):
            item = json.loads(proof.read_text())
            found[proof.stem] = item["strategy"]
            verdicts[item["verdict"]] += 1
    with closing(sqlite3.connect(quota, timeout=1)) as db:
        remaining = db.execute("SELECT remaining FROM quota").fetchone()[0]
    report = {
        "tasks": len(task_ids),
        "known_pairs": known,
        "worker_limit": settings.jobs,
        "model_parallelism": settings.model_jobs,
        "model_requests": settings.requests - remaining,
        "elapsed_seconds": round(time.monotonic() - started, 4),
        "found": found,
        "verdicts": dict(verdicts),
        "skipped_tasks": skipped,
        "compile_errors": compile_errors,
        "deadline_reached": bool(unfinished),
        "unfinished_tasks": sorted(unfinished, key=int),
    }
    save(output / "summary.json", report)
    return report
