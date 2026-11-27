import io
import json
import zipfile

import pytest

from harness.contest import download
from harness.engine import compare, evaluate
from harness.inputs import Grammar
from harness.model import Model
from harness.outbox import Outbox
from harness.sandbox import Program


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
            return {"accepted_pairs": ["3-1"]}
        return {
            "status": "completed",
            "results": [
                {"filename": "1-1.in", "verdict": "accepted"},
                {"filename": "1-2.in", "verdict": "rejected"},
            ],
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
    bad = tmp_path / "bad.cpp"
    bad.write_text("invalid example")
    assert Program(bad, cache).run(b"", 2).status == "compile_error"
