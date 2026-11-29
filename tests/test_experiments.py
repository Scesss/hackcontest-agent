import json
from types import SimpleNamespace

import pytest

from harness.blocks import partition
from harness.engine import evaluate
from harness.experiments import ExperimentModel, history
from harness.guidance import proposal, timing_input, timing_routes
from harness.inputs import EXPANDED_INPUT_BYTES
from harness.model import Model
from harness.sandbox import Program, Result


def test_last_request_is_reserved_for_a_hypothesis():
    model = ExperimentModel(live=True, budget=1)
    reply = model.ask(
        "blocks",
        "1-1",
        {
            "blocks": [{"id": f"L{i}-{i}"} for i in (1, 2, 3, 4, 5)],
            "review_routes": [{"lines": [5]}],
        },
    )
    assert reply["blocks"][0] == "L5-5"
    assert model.calls.total() == 0


def test_experiment_carries_route_and_format_feedback_without_inputs(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "summary.json").write_text(
        json.dumps({"model_calls": {"blocks:1-2": 1, "hypothesis:1-2": 2, "spec:1": 1}})
    )
    events = [
        {
            "event": "run",
            "pair": "1-2",
            "verdict": "match",
            "review_path": "search / monotone-interval",
            "input": "known-case",
            "actual": "answer",
        },
        {
            "event": "model_skip",
            "pair": "1-2",
            "model_reason": "truncated_response_json",
        },
        {"event": "model_skip", "pair": "1-3", "detail": "Model budget exhausted"},
    ]
    (run / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
    attempts, observations = history(tmp_path)
    assert attempts == {"1-2": 3}
    assert observations == {
        "1-2": [
            {"review_path": "search / monotone-interval", "verdict": "match"},
            {"verdict": "truncated_response_json"},
        ]
    }


def test_experiment_preserves_a_functional_route_outside_selected_blocks(tmp_path):
    candidate = tmp_path / "candidate.py"
    source = (
        "def long_block():\n"
        + "    print(0)\n" * 80
        + "def on_edge(a,b):\n    return cross(a,b) == 0\n"
    )
    candidate.write_text(source)
    first = partition(source, ".py")[0].id
    line = len(source.splitlines())
    calls = []

    class RecordingModel:
        functional_only = True

        def supports_block_reviews(self, pair):
            return False

        def ask(self, action, key, payload):
            calls.append(payload)
            if action == "blocks":
                return {"blocks": [first]}
            return {
                "line": line,
                "hypothesis": "The boundary test misses the segment bounds.",
                "prediction": "The predicate changes.",
                "params": {"input_text": "1\n"},
            }

    task = SimpleNamespace(
        id="1",
        paths={"2": candidate},
        reference_path=candidate,
        statement="Compare two integers.",
        grammar=None,
        history={"2": []},
        focus={},
        hypotheses={"2": set()},
    )
    data, reply = proposal(
        task, "2", RecordingModel(), "hypothesis", lambda *args, **fields: None
    )
    assert data == b"1\n"
    assert reply["review_path"] == "geometry / boundary"
    assert f"{line}:     return cross(a,b) == 0" in calls[-1]["candidate"]
    assert any(
        route["path"] == "geometry / boundary" for route in calls[-1]["review_routes"]
    )
    assert all(route["mode"] == "functional" for route in calls[-1]["review_routes"])


def test_timing_runs_before_modular_review_and_carries_result_between_batches(
    tmp_path, monkeypatch
):
    statement = "Test Fibonacci membership. Each query has at most 5000 digits."
    for name, source in {
        "reference.py": "print(input())\n",
        "candidate.py": "for x in range(1):\n    print(x % 7)\n",
        "validate.py": "pass\n",
    }.items():
        (tmp_path / name).write_text(source)
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "9",
                "statement": statement,
                "reference": "reference.py",
                "solutions": {"3": "candidate.py"},
                "validator": "validate.py",
                "compare": {"kind": "tokens"},
                "grammar": {"kind": "integer", "value": [1, 1000000]},
                "complete": False,
            }
        )
    )
    runs = []

    def run(program, data, seconds, **options):
        runs.append(program.path.stem)
        assert len(data) == 995203
        if program.path.stem == "validate":
            assert options == {}
            return Result("ok")
        if program.path.stem == "reference":
            assert options == {"output_limit": EXPANDED_INPUT_BYTES}
            return Result("ok", "No\n", seconds=0.1)
        if options == {"output_limit": EXPANDED_INPUT_BYTES}:
            return Result(
                "runtime_error", detail="ValueError: integer string conversion"
            )
        assert options == {
            "output_limit": EXPANDED_INPUT_BYTES,
            "python_digit_limit": 5001,
        }
        return Result("timeout", seconds=2)

    monkeypatch.setattr(Program, "run", run)
    first = Model(budget=1)
    first.replies = {
        "timing:9-3": [
            {
                "line": 2,
                "params": {"repeat_row": {"row": "9", "copies": 5000, "count": 199}},
            }
        ]
    }
    output = tmp_path / "first"
    result = evaluate([manifest], output, tmp_path / "cache", first, "guided", 0, 1, 0)
    assert result["model_calls"] == {"timing:9-3": 1}
    assert result["found"] == {"9-3": "timing"}
    assert runs == ["validate", "reference", "candidate", "candidate", "candidate"]
    assert (output / "timing/9-3.in").stat().st_size == 995203
    assert (output / "cases/9-3.in").stat().st_size == 995203
    witness = json.loads((output / "cases/9-3.json").read_text())
    assert witness["verdict"] == "runtime_error"
    assert "integer string conversion" in witness["detail"]
    assert witness["expected"] == "No\n"

    _, observations = history(tmp_path)
    second = Model(budget=1)
    ask = second.ask
    second.replies = {
        "hypothesis:9-3": [{"status": "no_case", "reason": "Exact equality."}]
    }

    def review(action, pair, payload):
        assert action == "hypothesis"
        assert payload["remainder_sites"] == [(2, "7")]
        assert payload["modular_focus"] == {
            "verdict": "repeated_timeout",
            "size_bytes": 995203,
            "reference_seconds": 0.1,
            "seconds": 2,
            "python_digit_limit": 5001,
        }
        return ask(action, pair, payload)

    monkeypatch.setattr(second, "ask", review)
    report = evaluate(
        [manifest],
        tmp_path / "second",
        tmp_path / "cache",
        second,
        "guided",
        0,
        1,
        0,
        prior_observations=observations,
    )
    assert report["model_calls"] == {"hypothesis:9-3": 1}
    assert history(tmp_path)[1]["9-3"][-1] == {
        "origin": "modular",
        "verdict": "reviewed",
    }

    with pytest.raises(ValueError, match="byte limit"):
        timing_input(
            SimpleNamespace(statement=statement, meta={"input_limit_bytes": 1_000_000}),
            {"repeat_row": {"row": "9", "copies": 5000, "count": 200}},
        )


def test_timing_prioritizes_short_queries_and_fills_the_fibonacci_byte_limit(tmp_path):
    source = tmp_path / "candidate.py"
    source.write_text(
        "a[f % mod].append(f)\nn = int(input())\nfor _ in range(n):\n"
        "    x = int(input())\n    if x in a[x % mod]:\n        print('Yes')\n"
    )
    task = SimpleNamespace(
        statement="Fibonacci membership with up to 5000 digits per query and a 1 MB file.",
        paths={"3": source},
    )
    routes = timing_routes(task, "3")
    assert [route["path"] for route in routes[:2]] == [
        "repeated queries / input-output-volume",
        "repeated queries / residue-bucket-scan",
    ]
    data = timing_input(
        task, {"repeat_row": {"row": "1", "count": "max", "max_count": 10**6}}
    )
    assert data == b"524284\n" + b"1\n" * 524284
    assert len(data) <= 1024**2 < len(data) + 2


def test_experiment_records_an_incidental_timeout_without_repeating_it(
    tmp_path, monkeypatch
):
    for name in ("reference", "candidate"):
        (tmp_path / f"{name}.py").write_text("print(input())\n")
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "statement": "Echo an integer.",
                "reference": "reference.py",
                "solutions": {"1": "candidate.py"},
                "complete": True,
                "grammar": {"kind": "integer", "value": [1, 10]},
                "compare": {"kind": "tokens"},
            }
        )
    )
    ran = []

    def run(program, data, seconds):
        ran.append(program.path.stem)
        return (
            Result("ok", "1\n")
            if program.path.stem == "reference"
            else Result("timeout")
        )

    monkeypatch.setattr(Program, "run", run)
    model = Model(functional_only=True)
    model.replies = {
        "hypothesis:1-1": [
            {
                "line": 1,
                "hypothesis": "The output differs.",
                "prediction": "Different answer.",
                "params": {"input_text": "1\n"},
            }
        ]
    }
    parked = []
    out = tmp_path / "run"
    summary = evaluate(
        [manifest],
        out,
        tmp_path / "cache",
        model,
        "guided",
        16,
        1,
        27,
        timeout_records=parked,
    )
    assert ran == ["reference", "candidate"]
    assert summary["found"] == {}
    (record,) = parked
    assert record["stage"] == "candidate" and record["pair"] == "1-1"
    (event,) = [
        e
        for e in map(json.loads, (out / "events.jsonl").read_text().splitlines())
        if e["event"] == "run"
    ]
    assert event["input"] == "" and event["digest"] == record["sha256"]
