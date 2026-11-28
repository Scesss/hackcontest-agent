import io
import json
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

from harness import pacing
from harness.model import DP_REVIEW, Model, NoModelReply


@pytest.mark.parametrize(("interval", "next_call"), [(None, 254), ("15", 209)])
def test_quota_cooldown_survives_new_model_and_covers_all_live_calls(
    tmp_path, monkeypatch, interval, next_call
):
    now = 100.0

    def advance(seconds):
        nonlocal now
        now += seconds

    monkeypatch.setattr(
        pacing, "time", SimpleNamespace(time=lambda: now, sleep=advance)
    )
    monkeypatch.setattr(pacing, "STATE", tmp_path)
    if interval is None:
        monkeypatch.delenv("HACK_MODEL_INTERVAL_SECONDS", raising=False)
    else:
        monkeypatch.setenv("HACK_MODEL_INTERVAL_SECONDS", interval)
    monkeypatch.setenv("TEAM_API_KEY", "fixture")
    monkeypatch.delenv("HACK_TOKEN", raising=False)
    attempts = []

    def endpoint(request, timeout):
        attempts.append((now, json.loads(request.data)["messages"][0]["content"]))
        advance(2)
        if len(attempts) == 1:
            raise HTTPError(
                request.full_url, 429, "quota", {"Retry-After": "90"}, io.BytesIO()
            )
        return io.BytesIO(b'{"choices":[{"message":{"content":"{}"}}]}')

    monkeypatch.setattr("urllib.request.urlopen", endpoint)
    model = Model(live=True, dp_hints=True)
    model.ask("hypothesis", "4-1", {"grammar": {"kind": "rows"}})
    assert model.calls.total() == 2
    Model(live=True).ask("blocks", "3-1", {})
    assert [t for t, _ in attempts] == [100, 192, next_call]
    assert DP_REVIEW in attempts[0][1] and DP_REVIEW not in attempts[2][1]


@pytest.mark.parametrize(
    ("response", "message", "reason"),
    [
        (None, "Qwen transport failure", "transport_failure"),
        (
            b"{secret-fixture",
            "Qwen API returned a malformed JSON envelope",
            "malformed_api_json",
        ),
        (
            b'{"choices":[{"message":{"content":"{secret-fixture"}}]}',
            "Qwen model output contains malformed JSON at line 1, column 2",
            "malformed_response_json",
        ),
        (
            b'{"choices":[{"finish_reason":"length","message":{"content":"{secret-fixture"}}]}',
            "Qwen reached its output limit before finishing JSON",
            "truncated_response_json",
        ),
        (
            b'"secret-fixture"',
            "Qwen response has an invalid structure",
            "invalid_response_shape",
        ),
        (
            b'{"choices":[{"message":{"content":"[]"}}]}',
            "Qwen response has an invalid structure",
            "invalid_response_shape",
        ),
    ],
)
def test_qwen_distinguishes_transient_transport_from_invalid_responses(
    monkeypatch, tmp_path, response, message, reason
):
    monkeypatch.setattr(pacing, "STATE", tmp_path)
    monkeypatch.setenv("HACK_TOKEN", "secret-fixture")

    def endpoint(request, timeout):
        if response is None:
            raise URLError("secret-fixture")
        return io.BytesIO(response)

    monkeypatch.setattr("urllib.request.urlopen", endpoint)
    model = Model(live=True, budget=1)
    with pytest.raises(NoModelReply) as raised:
        model.ask("direct", "case", {})
    assert str(raised.value) == message
    assert raised.value.reason == reason
    assert model.calls.total() == 1
    assert model.blocked is None
