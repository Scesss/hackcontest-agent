import io
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, Lock
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from harness import deadline, pacing
from harness.model import Model, NoModelReply

_REPLY = b'{"choices":[{"message":{"content":"{}"}}]}'


@pytest.fixture(autouse=True)
def isolated_pacing_state(tmp_path, monkeypatch):
    monkeypatch.setattr(pacing, "STATE", tmp_path)
    monkeypatch.setenv("HACK_TOKEN", "test-parallel-team")
    monkeypatch.setenv("HACK_MODEL_INTERVAL_SECONDS", "0")


@pytest.fixture
def fake_clock(monkeypatch):
    instant = 100.0

    def now():
        return instant

    def advance(seconds):
        nonlocal instant
        instant += seconds

    monkeypatch.setattr(pacing, "time", SimpleNamespace(time=now, sleep=advance))
    monkeypatch.setattr(deadline, "time", SimpleNamespace(monotonic=now))
    return now


def _quota_error(url, seconds):
    return HTTPError(
        url,
        429,
        "quota",
        {"Retry-After": str(seconds)},
        io.BytesIO(b'{"error":{"code":"quota_exhausted"}}'),
    )


def test_live_requests_overlap_but_never_exceed_shared_parallel_limit(monkeypatch):
    simultaneous = Event()
    release = Event()
    all_ready = Barrier(4)
    bookkeeping = Lock()
    active = 0
    peak = 0
    starts = 0

    def endpoint(request, timeout):
        nonlocal active, peak, starts
        with bookkeeping:
            active += 1
            starts += 1
            peak = max(peak, active)
            if active == 2:
                simultaneous.set()
        try:
            assert release.wait(timeout=4), "test did not release the request"
            return io.BytesIO(_REPLY)
        finally:
            with bookkeeping:
                active -= 1

    def request(index):
        model = Model(live=True, budget=1, parallelism=2, deadline=time.monotonic() + 8)
        all_ready.wait(timeout=4)
        assert model.ask("direct", str(index), {}) == {}
        return model.calls.total()

    monkeypatch.setattr("urllib.request.urlopen", endpoint)
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(request, i) for i in range(4)]
        try:
            assert simultaneous.wait(timeout=3), "live model requests were serialized"
            with bookkeeping:
                assert active == starts == 2
        finally:
            release.set()
        assert [job.result(timeout=4) for job in jobs] == [1, 1, 1, 1]
    assert starts == 4 and peak == 2


def test_a_429_cooldown_is_shared_between_models_and_honors_deadline(
    monkeypatch, fake_clock
):
    starts = []
    claims = []

    def endpoint(request, timeout):
        starts.append((request.get_header("Authorization"), fake_clock(), timeout))
        if len(starts) == 1:
            raise _quota_error(request.full_url, 90)
        return io.BytesIO(_REPLY)

    def take(name):
        claims.append(name)
        return True

    monkeypatch.setattr("urllib.request.urlopen", endpoint)
    origin = Model(
        live=True,
        budget=1,
        parallelism=2,
        deadline=220,
        claim_request=lambda: take("origin"),
    )
    with pytest.raises(NoModelReply, match="HTTP 429"):
        origin.ask("direct", "origin", {})

    expires = Model(
        live=True,
        parallelism=2,
        deadline=130,
        claim_request=lambda: take("expires"),
    )
    with pytest.raises(NoModelReply, match="deadline") as rejected:
        expires.ask("direct", "expires", {})
    assert rejected.value.reason == "deadline"
    assert expires.calls.total() == 0
    assert fake_clock() == 130

    monkeypatch.setenv("HACK_TOKEN", "different-team")
    assert (
        Model(live=True, parallelism=2, deadline=140).ask("direct", "other", {}) == {}
    )
    monkeypatch.setenv("HACK_TOKEN", "test-parallel-team")
    resumes = Model(
        live=True,
        parallelism=2,
        deadline=200,
        claim_request=lambda: take("resumes"),
    )
    assert resumes.ask("direct", "resumes", {}) == {}
    assert starts == [
        ("Bearer test-parallel-team", 100, 60),
        ("Bearer different-team", 130, 10),
        ("Bearer test-parallel-team", 190, 10),
    ]
    assert claims == ["origin", "resumes"]


def test_shared_claim_counts_each_network_attempt_including_a_retry(
    monkeypatch, fake_clock
):
    starts = []
    decisions = []
    remaining = 2

    def claim_request():
        nonlocal remaining
        accepted = remaining > 0
        decisions.append(accepted)
        remaining -= int(accepted)
        return accepted

    def endpoint(request, timeout):
        starts.append(fake_clock())
        if len(starts) == 1:
            raise _quota_error(request.full_url, 1)
        return io.BytesIO(_REPLY)

    monkeypatch.setattr("urllib.request.urlopen", endpoint)
    first = Model(live=True, parallelism=3, deadline=220, claim_request=claim_request)
    assert first.ask("direct", "retry", {}) == {}
    assert first.calls.total() == 2
    second = Model(live=True, parallelism=3, deadline=220, claim_request=claim_request)
    with pytest.raises(NoModelReply, match="Shared Qwen request budget") as rejected:
        second.ask("direct", "unpaid", {})
    assert rejected.value.reason == "budget"
    assert second.calls.total() == 0
    assert starts == [100, 160]
    assert decisions == [True, True, False]


def test_deadline_expires_while_another_model_owns_all_slots(monkeypatch):
    active = Event()
    release = Event()
    claims = []

    def endpoint(request, timeout):
        assert not active.is_set(), "queued request started despite the deadline"
        active.set()
        assert release.wait(timeout=4)
        return io.BytesIO(_REPLY)

    def claim():
        claims.append(True)
        return True

    monkeypatch.setattr("urllib.request.urlopen", endpoint)
    holder = Model(live=True, parallelism=1, deadline=time.monotonic() + 8)
    with ThreadPoolExecutor(max_workers=1) as pool:
        held = pool.submit(holder.ask, "direct", "holder", {})
        try:
            assert active.wait(timeout=3)
            waiting = Model(
                live=True,
                parallelism=1,
                deadline=time.monotonic() + 0.15,
                claim_request=claim,
            )
            with pytest.raises(NoModelReply, match="deadline") as rejected:
                waiting.ask("direct", "waiting", {})
            assert rejected.value.reason == "deadline"
            assert waiting.calls.total() == 0
            assert not claims
        finally:
            release.set()
        assert held.result(timeout=4) == {}
