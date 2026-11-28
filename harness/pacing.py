"""Serialize Qwen requests using the same contest key across local workers."""

import fcntl
import hashlib
import json
import os
import time
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError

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

    with state.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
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
