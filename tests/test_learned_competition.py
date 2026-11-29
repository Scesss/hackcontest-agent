import hashlib
import json
from contextlib import closing

import pytest

from harness.engine import evaluate
from harness.model import Model
from harness.outbox import Outbox

VALIDATOR = """\
def validate(data: bytes) -> bool:
    lines = data.splitlines()
    if len(lines) != 1:
        return False
    fields = lines[0].split()
    if len(fields) != 2 or not all(field.isdigit() for field in fields):
        return False
    number, divisor = map(int, fields)
    return 1 <= divisor <= number <= 100 and number % divisor == 0
"""


@pytest.mark.docker
def test_raw_task_learns_validator_before_accepting_counterexample(tmp_path):
    manifest = tmp_path / "problem.json"
    statement = (
        "Read one line with integers n and d, where 1 <= d <= n <= 100 "
        "and d divides n exactly. Print the integer quotient n/d."
    )
    manifest.write_text(
        json.dumps(
            {
                "id": "4",
                "statement": statement,
                "reference": "reference.py",
                "solutions": {"1": "variant.py"},
                "compare": {"kind": "tokens"},
                "samples": [{"input": "8 2\n", "output": "4\n"}],
            }
        )
    )
    read = "n, d = map(int, input().split())\n"
    (tmp_path / "reference.py").write_text(read + "print(n // d)\n")
    (tmp_path / "variant.py").write_text(
        read + "print(0 if n in (10, 12) else n // d)\n"
    )
    invalid = "10 3\n"
    valid = "12 3\n"

    class StubModel(Model):
        def ask(self, action, pair, payload):
            name = f"{action}:{pair}"
            self.calls[name] += 1
            if action == "spec":
                assert pair == "4"
                assert payload["statement"] == statement
                if self.calls[name] == 2:
                    assert payload["schema_error"]
                return {"grammar": {"kind": "unknown"}, "complete": False}
            if action == "input_validator":
                assert pair == "4"
                assert payload["samples"] == ["8 2\n"]
                return {"source": VALIDATOR}
            assert (action, pair) == ("hypothesis", "4-1")
            data = invalid if self.calls[name] == 1 else valid
            return {
                "line": 2,
                "hypothesis": "The variant discards the quotient for two numbers.",
                "prediction": "The variant incorrectly prints zero.",
                "params": {"input_text": data},
            }

    model = StubModel(live=True, budget=5, timing_review=False, iterative_review=True)
    output = tmp_path / "run"
    queue = Outbox(tmp_path / "outbox.sqlite", None)
    with closing(queue.db):
        report = evaluate(
            [manifest],
            output,
            tmp_path / "cache",
            model,
            "guided",
            0,
            2,
            27,
            outbox=queue,
            deterministic_first=True,
        )
        assert queue.summary() == {"pending": 1}
        ((pair, candidate, provenance),) = queue.db.execute(
            "SELECT pair, input, provenance FROM cases"
        )
        assert (pair, candidate) == ("4-1", valid.encode())

    assert report["found"] == {"4-1": "hypothesis"}
    assert report["model_calls"] == {
        "spec:4": 2,
        "input_validator:4": 1,
        "hypothesis:4-1": 2,
    }
    proof = json.loads((output / "cases" / "4-1.json").read_text())
    assert (output / "cases" / "4-1.in").read_text() == valid
    assert proof["verdict"] == "wrong_answer"
    assert (proof["expected"].strip(), proof["actual"].strip()) == ("4", "0")
    assert proof["proposal"]["input_validation"] == "model-validator"
    assert json.loads(provenance) == proof["proposal"]

    events = [
        json.loads(line) for line in (output / "events.jsonl").read_text().splitlines()
    ]
    assert any(event["event"] == "learned_validator" for event in events)
    invalid_digest = hashlib.sha256(invalid.encode()).hexdigest()
    assert any(
        event["event"] == "validator_rejected" and event["digest"] == invalid_digest
        for event in events
    )
    assert not any(
        event["event"] == "run" and event["digest"] == invalid_digest
        for event in events
    )
