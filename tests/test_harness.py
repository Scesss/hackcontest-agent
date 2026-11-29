import io
import json
import zipfile

import pytest

from harness.contest import download
from harness.engine import compare, evaluate
from harness.guidance import FLOAT_REVIEW, float_lines, hints, proposal
from harness.inputs import Grammar
from harness.model import Model
from harness.outbox import Outbox
from harness.sandbox import Program, Result


def test_precision_hint_routing(tmp_path):
    from types import SimpleNamespace

    path = tmp_path / "candidate.py"
    path.write_text(
        '# sqrt(a)\nlabel = "float"\na = n // 3\nb = n / 3\nif b == a: pass\n'
    )
    assert float_lines(path.read_text(), ".py") == [4]
    assert {"lines": [5, 4], "question": FLOAT_REVIEW} in hints(path.read_text(), ".py")
    assert float_lines("/* double\nsqrt(x) */\nauto e = 1e-7; // float", ".cpp") == [3]
    assert float_lines("x = 1\nx /= 3", ".py") == [2]
    payloads = []

    class Recorder:
        def ask(self, action, pair, payload):
            payloads.append(payload)
            return {"input": "1\n"}

    task = SimpleNamespace(
        id="6", paths={"1": path}, statement="", reference_path=path, grammar=None
    )
    proposal(task, "1", Recorder(), "direct", None)
    assert payloads[-1]["precision_review"] == FLOAT_REVIEW
    path.write_text("print(5 // 3)")
    proposal(task, "1", Recorder(), "direct", None)
    assert "precision_review" not in payloads[-1]


def test_input_relations_and_determinism():
    schema = Grammar(
        {
            "kind": "array",
            "size": [1, 3],
            "value": [-2, 2],
            "total_size": 4,
            "cases": [1, 2],
            "sorted": True,
            "distinct": True,
        }
    )
    assert schema.valid(b"2\n2\n-1 1\n2\n0 2\n")
    for invalid in (
        b"1\n2\n1 0",
        b"1\n2\n1 1",
        b"1\n2\n0",
        b"1\n2\n0 3",
        b"2\n3\n-2 0 2\n2\n-1 0",
        b"1\n1\n0\nextra",
    ):
        assert not schema.valid(invalid)
    assert list(schema.suite(17, 10)) == list(schema.suite(17, 10))
    assert all(schema.valid(case) for case in schema.suite(17, 10))
    with pytest.raises(ValueError, match="Unsupported"):
        Grammar({"kind": "array", "size": [1, 3], "value": [-2, 2], "prime": True})


def test_graph_and_tolerance():
    graph = Grammar(
        {"kind": "graph", "size": [1, 4], "edges": [0, 5], "connected": True}
    )
    assert graph.valid(b"1 0")
    assert not graph.valid(b"3 1\n1 2")
    assert not graph.valid(b"2 2\n1 2\n2 1")
    assert not graph.valid(b"2 1\n2 2")
    rule = {"kind": "float", "abs": 0.01, "rel": 0.001}
    assert compare(rule, "0 200", "0.01 200.2") is True
    assert compare(rule, "0 200", "0.011 200.2") is False
    assert compare(rule, "0", "NaN") is False
    assert compare({"kind": "checker_required"}, "1 2", "2 1") is None


@pytest.mark.parametrize("abs_tol,rel_tol", [("0.1", "0"), ("0", "0.1")])
def test_decimal_comparison_distinguishes_values_at_either_side_of_tolerance(
    abs_tol, rel_tol
):
    rule = {"kind": "float", "abs": abs_tol, "rel": rel_tol}
    assert compare(rule, "1", "1.099999999999999999999999999999") is True
    assert compare(rule, "1", "1.1") is True
    assert compare(rule, "1", "1.100000000000000000000000000001") is False


def test_invalid_unicode_proposal_keeps_validation_feedback(tmp_path):
    manifest = tmp_path / "problem.json"
    (tmp_path / "echo.py").write_text("print(input())\n")
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "statement": "Echo an integer.",
                "reference": "echo.py",
                "solutions": {"1": "echo.py"},
                "grammar": {"kind": "integer", "value": [0, 3]},
                "complete": True,
                "compare": {"kind": "tokens"},
            }
        )
    )
    model = Model()
    model.replies = {
        "hypothesis:1-1": [
            {
                "line": 1,
                "hypothesis": "Invalid input should be rejected",
                "prediction": "Validation records a rejection",
                "params": {"input_text": "x" * 159 + "я"},
            }
        ]
    }
    out = tmp_path / "run"
    evaluate([manifest], out, tmp_path / "cache", model, "guided", 0, 1, 27)
    events = [
        json.loads(line) for line in (out / "events.jsonl").read_text().splitlines()
    ]
    (feedback,) = (event for event in events if event["event"] == "proposal_feedback")
    assert feedback["verdict"] == "input_violates_grammar"
    assert feedback["input"] == "x" * 159 + "я"


def test_boundary_first_uses_actual_maximum_and_reviews_only_open_pairs(
    tmp_path, monkeypatch
):
    for name in ("reference", "maximum_bug", "small_bug"):
        (tmp_path / f"{name}.py").write_text("print(input())\n")

    def run(program, data, seconds):
        n = int(data)
        wrong = {"maximum_bug": 10**9, "small_bug": 1}.get(program.path.stem) == n
        return Result("ok", str(0 if wrong else n))

    monkeypatch.setattr(Program, "run", run)
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "statement": "Echo an integer from 1 to 1000000000.",
                "reference": "reference.py",
                "solutions": {"1": "maximum_bug.py", "2": "small_bug.py"},
                "grammar": {"kind": "integer", "value": [1, 10**9]},
                "complete": True,
                "compare": {"kind": "tokens"},
            }
        )
    )
    model = Model()
    model.replies = {
        "hypothesis:1-2": [
            {
                "line": 1,
                "hypothesis": "The first input is mishandled.",
                "prediction": "It prints zero.",
                "params": {"input_text": "1\n"},
            }
        ],
    }
    out = tmp_path / "run"
    summary = evaluate(
        [manifest],
        out,
        tmp_path / "cache",
        model,
        "guided",
        0,
        1,
        27,
        boundary_first=True,
    )
    events = [
        json.loads(line) for line in (out / "events.jsonl").read_text().splitlines()
    ]
    assert summary["found"] == {"1-1": "baseline", "1-2": "hypothesis"}
    assert summary["model_calls"] == {"hypothesis:1-2": 1}
    assert (out / "cases/1-1.in").read_bytes() == b"1000000000\n"
    assert [(e["pair"], e["input"]) for e in events if e["event"] == "run"] == [
        ("1-1", "1000000000\n"),
        ("1-2", "1000000000\n"),
        ("1-2", "999999937\n"),
        ("1-2", "999950884\n"),
        ("1-2", "1\n"),
    ]


def test_queue_after_lost_reply_and_partial_verdict(tmp_path):
    clock = [100.0]
    uploads = []

    def fake(cmd, *args):
        if cmd == "submit":
            uploads.append((args[0].read_bytes(), args[2]))
            if len(uploads) == 1:
                raise RuntimeError("lost response")
            return {"submission_id": "sub_abc"}
        if cmd == "progress":
            return {"results": {"3-1": "HACKED", "3-2": []}}
        return {
            "status": "completed",
            "results": {"1-1": "HACKED", "1-2": "rejected"},
        }

    db = tmp_path / "state.sqlite"
    q = Outbox(db, fake, lambda: clock[0])
    proof = {"provider": "live-qwen", "reply": {"params": {"size": 1}}}
    q.refresh()
    assert q.known("3-1")
    assert q.add("1-1", b"7\n", proof) and q.add("1-2", b"8\n", proof)
    with pytest.raises(RuntimeError, match="lost response"):
        q.pump(tmp_path)
    q.db.close()
    q = Outbox(db, fake, lambda: clock[0])
    q.pump(tmp_path)
    assert len(uploads) == 1
    clock[0] += 31
    q.pump(tmp_path)
    assert uploads[0] == uploads[1]
    with zipfile.ZipFile(io.BytesIO(uploads[0][0])) as archive:
        assert archive.namelist() == ["1-1.in", "1-2.in"]
    clock[0] += 6
    q.pump(tmp_path)
    assert not q.active()
    assert q.known("1-1") and not q.known("1-2")
    assert not q.add("1-2", b"8\n", proof)
    assert q.add("1-2", b"9\n", proof)
    q.db.close()


def test_public_client_import_keeps_raw_and_skips_unknown(tmp_path):
    sample = {
        "data": {
            "problem": {"id": 1, "statement": "Return x", "language": "python"},
            "correct_solution": "print(input())",
            "wrong_solutions": [{"id": 1, "code": "print(0)"}],
        }
    }

    def client(command, *args):
        if command == "problems":
            return {"problems": [{"id": 1}, {"id": 2}]}
        return sample if args[0] == "1" else {"unexpected": "shape"}

    manifests = download(client, tmp_path)
    assert len(manifests) == 1
    assert json.loads(manifests[0].read_text())["solutions"] == {"1": "variant-1.py"}
    assert json.loads((tmp_path / "raw/1.json").read_text()) == sample
    assert "2" in json.loads((tmp_path / "import-errors.json").read_text())


@pytest.mark.docker
def test_checker_validator_oracle_and_phase_routing(tmp_path):
    def source(name, code):
        p = tmp_path / name
        p.write_text(code)
        p.chmod(0o600)
        return name

    manifest = tmp_path / "problem.json"
    data = {
        "id": "7",
        "statement": "Output either sign of the input integer",
        "grammar": {"kind": "integer", "value": [1, 4]},
        "complete": True,
        "reference": source("ref.py", "print(int(input()))"),
        "solutions": {
            "1": source("other.py", "print(-int(input()))"),
            "2": source("bad.cpp", '#include <cstdio>\nint main(){puts("0");}'),
        },
        "validator": source(
            "val.py", "import sys\nsys.exit(0 if int(input()) in (2,3,4) else 1)"
        ),
        "checker": source(
            "check.py",
            "import json, sys\nr=json.load(sys.stdin)\nprint('OK' if abs(int(r['output'])) == int(r['input']) else 'WA')",
        ),
        "samples": [{"input": "2\n"}],
    }
    manifest.write_text(json.dumps(data))
    out = tmp_path / "run"
    result = evaluate([manifest], out, tmp_path / "cache", Model(), "local", 1, 1, 27)
    assert result["found"] == {"7-2": "sample"}
    assert "validator_rejected" in (out / "events.jsonl").read_text()
    assert (out / "cases/7-2.in").read_bytes() == b"2\n"
    (tmp_path / "ref.py").write_text("raise ValueError('bad oracle')")
    broken = evaluate(
        [manifest], tmp_path / "broken", tmp_path / "cache", Model(), "local", 1, 1, 27
    )
    assert not broken["found"]
    assert "reference_error" in (tmp_path / "broken/events.jsonl").read_text()


@pytest.mark.docker
def test_runner_failure_modes(tmp_path):
    path = tmp_path / "demo.py"
    cache = tmp_path / "cache"
    path.write_text("import time; time.sleep(3)")
    assert Program(path, cache).run(b"", 0.2).status == "timeout"
    path.write_text("raise ValueError('example')")
    assert Program(path, cache).run(b"", 2).status == "runtime_error"
    path.write_text("print('x'*100000)")
    assert Program(path, cache).run(b"", 2).status == "output_limit"
    large = Program(path, cache).run(b"", 2, output_limit=200000)
    assert large.status == "ok" and len(large.output) == 100001
    bad = tmp_path / "bad.cpp"
    bad.write_text("invalid example")
    assert Program(bad, cache).run(b"", 2).status == "compile_error"


@pytest.mark.parametrize("live_tool", [False, True])
def test_deterministic_inputs_reach_the_differential_checker(
    tmp_path, monkeypatch, live_tool
):
    for name in ("reference", "first", "second"):
        (tmp_path / f"{name}.py").write_text("print(input())\n")

    def run(program, data, seconds):
        value = int(data)
        wrong = program.path.stem in {"first", "second"} and value == 10**9
        return Result("ok", str(0 if wrong else value))

    monkeypatch.setattr(Program, "run", run)
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "statement": "Echo one integer from 1 to 1000000000.",
                "reference": "reference.py",
                "solutions": {"1": "first.py", "2": "second.py"},
                "grammar": {"kind": "integer", "value": [1, 10**9]},
                "complete": True,
                "compare": {"kind": "tokens"},
            }
        )
    )
    model = Model(live=live_tool, budget=int(live_tool))
    queue = None
    if live_tool:
        monkeypatch.setenv("TEAM_API_KEY", "mock-team-key")

        def respond(request, key, name):
            assert name == "hypothesis:1-1"
            body = json.loads(request.data)
            payload = json.loads(body["messages"][1]["content"])
            assert payload["review_skills"][0]["id"] == "boundaries"
            assert "boundary_maximum" in payload["input_tools"]
            reply = {
                "line": 1,
                "hypothesis": "The maximum is mishandled.",
                "prediction": "The variant prints zero.",
                "params": {"tool": "boundary_maximum"},
            }
            model.calls[name] += 1
            return {"choices": [{"message": {"content": json.dumps(reply)}}]}

        monkeypatch.setattr(model, "_send", respond)
        queue = Outbox(tmp_path / "state.sqlite", None)
    out = tmp_path / "run"
    try:
        report = evaluate(
            [manifest],
            out,
            tmp_path / "cache",
            model,
            "guided",
            6,
            1,
            27,
            outbox=queue,
            deterministic_first=not live_tool,
        )
        origin = "hypothesis" if live_tool else "deterministic"
        assert report["found"] == {"1-1": origin, "1-2": origin}
        assert report["model_requests"] == int(live_tool)
        assert (out / "cases/1-1.in").read_bytes() == b"1000000000\n"
        assert (out / "cases/1-2.in").read_bytes() == b"1000000000\n"
        if queue:
            assert queue.summary() == {"pending": 2}
    finally:
        if queue:
            queue.db.close()


def test_contest_search_queues_deterministic_first_and_asks_only_remaining(
    tmp_path, monkeypatch
):
    for name in ("reference", "maximum_bug", "middle_bug"):
        (tmp_path / f"{name}.py").write_text("print(input())\n")
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "statement": "Echo an integer from 1 to 1000000000.",
                "reference": "reference.py",
                "solutions": {"1": "maximum_bug.py", "2": "middle_bug.py"},
                "grammar": {"kind": "integer", "value": [1, 10**9]},
                "complete": True,
                "compare": {"kind": "tokens"},
            }
        )
    )

    def run(program, data, seconds):
        value = int(data)
        wrong = {"maximum_bug": 10**9, "middle_bug": 1337}.get(
            program.path.stem
        ) == value
        return Result("ok", str(0 if wrong else value))

    monkeypatch.setattr(Program, "run", run)
    queue = Outbox(tmp_path / "state.sqlite", None)

    class StubModel(Model):
        def ask(self, action, pair, payload):
            assert (action, pair) == ("hypothesis", "1-2")
            assert queue.known("1-1")
            assert not queue.known("1-2")
            self.calls[f"{action}:{pair}"] += 1
            return {
                "line": 1,
                "hypothesis": "The variant discards the value 1337.",
                "prediction": "Zero appears in place of 1337.",
                "params": {"input_text": "1337\n"},
            }

    try:
        report = evaluate(
            [manifest],
            tmp_path / "run",
            tmp_path / "cache",
            StubModel(live=True, budget=1),
            "guided",
            3,
            1,
            27,
            outbox=queue,
            deterministic_first=True,
        )
        assert report["found"] == {"1-1": "deterministic", "1-2": "hypothesis"}
        assert report["model_requests"] == 1
        stored = dict(queue.db.execute("SELECT pair, provenance FROM cases"))
        assert json.loads(stored["1-1"])["provider"] == "deterministic"
        assert json.loads(stored["1-2"])["provider"] == "live-qwen"
        assert queue.summary() == {"pending": 2}
    finally:
        queue.db.close()


def test_hybrid_reserves_hypotheses_for_open_pairs(tmp_path, monkeypatch):
    code = "def read():\n    return int(input())\n\ndef emit(n):\n    print(n)\n\nemit(read())\n"
    for name in ("reference", "candidate1", "candidate2"):
        (tmp_path / f"{name}.py").write_text(code)
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "statement": "Echo an integer from 1 to 10.",
                "reference": "reference.py",
                "solutions": {"1": "candidate1.py", "2": "candidate2.py"},
                "grammar": {"kind": "integer", "value": [1, 10]},
                "complete": True,
                "compare": {"kind": "tokens"},
            }
        )
    )

    def run(program, data, seconds):
        value = int(data)
        wrong = program.path.stem == f"candidate{value}"
        return Result("ok", str(0 if wrong else value))

    monkeypatch.setattr(Program, "run", run)

    class StubModel(Model):
        def ask(self, action, pair, payload):
            assert action == "hypothesis"
            self.calls[f"{action}:{pair}"] += 1
            value = pair[-1]
            return {
                "line": 5,
                "hypothesis": f"The variant prints zero for {value}.",
                "prediction": "Zero instead of the input value.",
                "params": {"input_text": value + "\n"},
            }

    report = evaluate(
        [manifest],
        tmp_path / "run",
        tmp_path / "cache",
        StubModel(live=True, budget=2, timing_review=False),
        "guided",
        0,
        1,
        27,
        deterministic_first=True,
    )
    assert report["found"] == {"1-1": "hypothesis", "1-2": "hypothesis"}
    assert report["model_requests"] == 2
