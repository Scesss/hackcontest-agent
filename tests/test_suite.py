import json
from zipfile import ZipFile

from harness.engine import evaluate
from harness.model import Model
from harness.sandbox import Program, Result
from harness.suite import load_suite, pack_checked


def test_suite_checks_first_and_does_not_feed_inputs_to_model(tmp_path, monkeypatch):
    for name in ("reference", "suite_only", "model_only"):
        (tmp_path / f"{name}.py").write_text("print(input())\n")
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "statement": "Echo an integer.",
                "reference": "reference.py",
                "solutions": {"1": "suite_only.py", "2": "model_only.py"},
                "complete": True,
                "grammar": {"kind": "integer", "value": [1, 100]},
                "compare": {"kind": "tokens"},
            }
        )
    )

    def run(program, data, seconds):
        n = int(data)
        wrong = {"suite_only": 71, "model_only": 12}.get(program.path.stem) == n
        return Result("ok", str(0 if wrong else n))

    model = Model(functional_only=True)
    calls = []

    def ask(action, pair, payload):
        calls.append((action, pair, payload["observations"]))
        return {
            "line": 999 if len(calls) == 1 else 1,
            "hypothesis": {} if len(calls) == 2 else "The echo changes the value.",
            "prediction": "It prints zero.",
            "params": {"input_text": "12\n"},
        }

    monkeypatch.setattr(Program, "run", run)
    monkeypatch.setattr(model, "ask", ask)
    source = tmp_path / "inputs" / "1"
    source.mkdir(parents=True)
    (source / "first.in").write_bytes(b"71\n")
    (source / "duplicate.in").write_bytes(b"71\n")
    cases = load_suite(source.parent)
    assert cases == {"1": (b"71\n",)}
    out = tmp_path / "run"
    result = evaluate(
        [manifest],
        out,
        tmp_path / "cache",
        model,
        "guided",
        0,
        3,
        27,
        local_inputs=cases,
    )
    assert result["found"] == {"1-1": "suite", "1-2": "hypothesis"}
    assert calls == [
        ("hypothesis", "1-2", []),
        ("hypothesis", "1-2", [{"verdict": "invalid_source_line"}]),
        (
            "hypothesis",
            "1-2",
            [
                {"verdict": "invalid_source_line"},
                {"verdict": "invalid_hypothesis_shape"},
            ],
        ),
    ]
    with ZipFile(pack_checked(out, result["found"])) as archive:
        assert archive.namelist() == ["1-1.in", "1-2.in"]
        assert archive.read("1-1.in") == b"71\n"
        assert archive.read("1-2.in") == b"12\n"
