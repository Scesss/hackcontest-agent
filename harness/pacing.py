"""Coordinate request starts, active slots and 429 cooldown per contest key."""

import fcntl
import hashlib
import json
import os
import time
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError

from .deadline import bounded_timeout

INTERVAL = 60
STATE = Path(__file__).resolve().parents[1] / "contest-data" / "model-pacing"


def retry_delay(header, now):
    if not header:
        return 0
    if header.isdecimal():
        return int(header)
    try:
        return max(0, parsedate_to_datetime(header).timestamp() - now)
    except (TypeError, ValueError, OverflowError):
        return 0


@contextmanager
def _lock(path, *, shared=False, deadline=None):
    with path.open("a") as handle:
        operation = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        while True:
            try:
                fcntl.flock(handle, operation | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(bounded_timeout(0.1, deadline))
        yield


@contextmanager
def model_slot(key):
    interval = int(os.environ.get("HACK_MODEL_INTERVAL_SECONDS", INTERVAL))
    if interval < 1:
        raise ValueError("HACK_MODEL_INTERVAL_SECONDS must be positive")
    STATE.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(key.encode()).hexdigest()
    state = STATE / (name + ".json")
    temporary = state.with_suffix(".tmp")

    def record(delay, penalty):
        temporary.write_text(json.dumps([time.time() + delay, penalty]))
        temporary.replace(state)

    with _lock(state.with_suffix(".gate")), _lock(state.with_suffix(".lock")):
        ready, previous = json.loads(state.read_text()) if state.exists() else (0, 0)
        while (delay := ready - time.time()) > 0:
            time.sleep(delay)
        record(interval, previous)
        delay, penalty = interval, 0
        try:
            yield
        except HTTPError as exc:
            if exc.code == 429:
                penalty = min(900, max(INTERVAL, interval, 2 * previous))
                delay = max(
                    penalty, retry_delay(exc.headers.get("Retry-After"), time.time())
                )
            raise
        finally:
            record(delay, penalty)


@contextmanager
def _active_slot(state, concurrency, deadline):
    while True:
        for index in range(concurrency):
            with state.with_suffix(f".slot-{index}").open("a") as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                yield
                return
        time.sleep(bounded_timeout(0.1, deadline))


@contextmanager
def parallel_model_slot(key, concurrency, deadline):
    interval = float(os.environ.get("HACK_MODEL_INTERVAL_SECONDS", "2"))
    if not 0 <= interval <= 900 or not 1 <= concurrency <= 16:
        raise ValueError("Invalid Qwen parallelism or request interval")
    STATE.mkdir(parents=True, exist_ok=True)
    state = STATE / (hashlib.sha256(key.encode()).hexdigest() + ".json")
    lock = state.with_suffix(".lock")
    temporary = state.with_suffix(".tmp")

    def read():
        return json.loads(state.read_text()) if state.exists() else (0, 0)

    def record(ready, penalty):
        temporary.write_text(json.dumps([ready, penalty]))
        temporary.replace(state)

    with (
        _lock(state.with_suffix(".gate"), shared=True, deadline=deadline),
        _active_slot(state, concurrency, deadline),
    ):
        while True:
            with _lock(lock, deadline=deadline):
                bounded_timeout(1, deadline)
                ready, previous = read()
                now = time.time()
                if ready <= now:
                    next_start = now + interval
                    record(next_start, previous)
                    break
            time.sleep(bounded_timeout(min(0.25, ready - now), deadline))
        try:
            yield
        except HTTPError as exc:
            if exc.code == 429:
                with _lock(lock, deadline=deadline):
                    ready, previous = read()
                    penalty = min(900, max(INTERVAL, interval, 2 * previous))
                    now = time.time()
                    delay = max(
                        penalty, retry_delay(exc.headers.get("Retry-After"), now)
                    )
                    record(max(ready, now + delay), penalty)
            raise
        else:
            if previous:
                with _lock(lock, deadline=deadline):
                    ready, penalty = read()
                    if (ready, penalty) == (next_start, previous):
                        record(ready, 0)
