import json
from types import SimpleNamespace

from harness.blocks import partition
from harness.engine import evaluate
from harness.experiments import ExperimentModel, history
from harness.guidance import proposal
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
