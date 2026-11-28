import io
import json
import sys
from contextlib import nullcontext
from urllib.error import HTTPError

import pytest

from harness.__main__ import main, options
from harness.sandbox import Program, Result


def test_experiment_keeps_making_hypotheses_until_quota(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    problem = data / "online" / "problems" / "1"
    problem.mkdir(parents=True)
    for name in ("reference", "candidate", "already_scored"):
        (problem / f"{name}.py").write_text("print(input())\n")
    (problem / "problem.json").write_text(
        json.dumps(
            {
                "id": "1",
                "statement": "Echo an integer.",
                "reference": "reference.py",
                "solutions": {"1": "candidate.py", "2": "already_scored.py"},
                "complete": True,
                "grammar": {"kind": "integer", "value": [1, 20]},
                "compare": {"kind": "tokens"},
            }
        )
    )

    contest_calls = []

    def contest(action):
        contest_calls.append(action)
        return {"accepted_pairs": ["1-2"]}

    monkeypatch.setattr("harness.experiments.Client", lambda path: contest)
    monkeypatch.setattr("harness.model.token", lambda: "fixture")
    monkeypatch.setattr("harness.model.model_slot", lambda key: nullcontext())
    monkeypatch.setattr(
        Program, "run", lambda program, data, seconds: Result("ok", data.decode())
    )
    attempts = []

    def qwen(request, timeout):
        assert len(attempts) < 11, "Requests continued after the quota response"
        attempts.append(request)
        number = len(attempts)
        if number > 9:
            raise HTTPError(
                request.full_url,
                429,
                "quota",
                {"Retry-After": "60"},
                io.BytesIO(b'{"error":{"code":"insufficient_quota"}}'),
            )
        reply = {
            "line": 1,
            "hypothesis": f"Check integer {number}.",
            "prediction": "The output differs.",
            "params": {"input_text": f"{number}\n"},
        }
        envelope = {"choices": [{"message": {"content": json.dumps(reply)}}]}
        return io.BytesIO(json.dumps(envelope).encode())

    monkeypatch.setattr("urllib.request.urlopen", qwen)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "harness",
            "experiment",
            "--until-quota",
            "--data",
            str(data),
            "--runs",
            str(tmp_path / "runs"),
        ],
    )

    assert main() == 0
    report = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert contest_calls == ["progress"]
    assert report["pairs"] == 1
    assert report["model_calls"] == {"hypothesis:1-1": len(attempts)}
    assert report["diagnostics"]["run_verdicts"] == {"match": 9}
    assert "429 (insufficient_quota)" in report["model_stop"]


def test_experiment_cannot_combine_request_cap_and_quota_mode(monkeypatch):
    monkeypatch.setattr(
        sys, "argv", ["harness", "experiment", "--until-quota", "--requests", "8"]
    )
    with pytest.raises(SystemExit) as error:
        options()
    assert error.value.code == 2
