import json
import zipfile

import pytest

from harness.archive import load_archive
from harness.blocks import focused_source, partition
from harness.engine import evaluate
from harness.inputs import Grammar
from harness.model import Model, NoModelReply
from harness.outbox import Outbox


def test_import_official_archive_layout(tmp_path):
    archive = tmp_path / "problems.zip"
    fence = chr(96) * 3
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(
            "4/statement.md",
            f"# Example\n### Пример\n{fence}\n1\n{fence}\n{fence}\n2\n{fence}",
        )
        z.writestr("4/4-correct.py", "print(input())")
        z.writestr("4/4-1.cpp", "int main() {}")
        z.writestr("../escaped.py", "")
    (path,) = load_archive(archive, tmp_path / "import")
    meta = json.loads(path.read_text())
    assert meta["reference"] == "4-correct.py"
    assert meta["solutions"] == {"1": "4-1.cpp"}
    assert meta["samples"] == [{"input": "1\n", "output": "2\n"}]
    assert not (tmp_path / "escaped.py").exists()


def test_mixed_line_format():
    g = Grammar(
        {
            "kind": "rows",
            "sections": [
                {
                    "fields": [
                        {"name": "n", "min": 1, "max": 8},
                        {"name": "m", "min": 1, "max": "$n"},
                    ]
                },
                {
                    "repeat": "$m",
                    "fields": [{"name": "x", "min": 0, "max": 8, "count": "$n"}],
                },
            ],
        }
    )
    assert g.valid(b"3 2\n1 3 4\n5 4 0")
    assert not g.valid(b"3 2\n1 3 4\n5 4")
    assert not g.valid(b"3 4\n1 3 4\n5 4 0")
    assert not g.valid(b"3 2\n1 3 4\n5 4 0\n9")


@pytest.mark.parametrize("suffix", [".py", ".cpp"])
def test_block_map_preserves_original_lines_and_includes_called_function(suffix):
    if suffix == ".py":
        lines = ["def twice(x):", "    return x+x", "", "def main():", "    x=0"]
        lines += ["    x += 1"] * 24 + ["    while x < 30:", "        x = twice(x)"]
        lines += ["    x += 2"] * 24 + ["    return x"]
    else:
        lines = ["int twice(int x) { return x+x; }", "int main() {", "int x=0;"]
        lines += ["x += 1;"] * 24 + ["while (x < 30) {", "x = twice(x);", "}"]
        lines += ["x += 2;"] * 24 + ["return x;", "}"]
    source = "\n".join(lines)
    blocks = partition(source, suffix)
    assert [i for b in blocks for i in range(b.start, b.end + 1)] == list(
        range(1, len(lines) + 1)
    )
    selected = next(
        b for b in blocks if any("= twice" in s for s in lines[b.start - 1 : b.end])
    )
    context, visible = focused_source(source, blocks, [selected.id])
    assert 1 in visible and len(visible) < len(lines)
    assert "twice" in context
    assert sum(b.owner == "main" for b in blocks) > 1


@pytest.mark.docker
def test_competition_requires_model_proposal_and_records_origin(tmp_path, monkeypatch):
    folder = tmp_path / "task"
    folder.mkdir()
    (folder / "ref.py").write_text("print(int(input()))")
    (folder / "variant.py").write_text("print(0)")
    meta = {
        "id": "3",
        "statement": "Output the integer",
        "reference": "ref.py",
        "solutions": {"1": "variant.py"},
        "samples": [{"input": "1\n", "output": "1\n"}],
        "grammar": {"kind": "integer", "value": [1, 5]},
        "compare": {"kind": "tokens"},
        "complete": True,
    }
    manifest = folder / "problem.json"
    manifest.write_text(json.dumps(meta))
    queue = Outbox(tmp_path / "outbox.db", None)
    model = Model(live=True)

    def unavailable(*args):
        raise NoModelReply("offline")

    monkeypatch.setattr(model, "ask", unavailable)

    def run(label):
        return evaluate(
            [manifest],
            tmp_path / label,
            tmp_path / "cache",
            model,
            "guided",
            3,
            1,
            27,
            queue,
        )

    assert run("no-model")["local_witnesses"] == 0
    assert not queue.active()
    with pytest.raises(ValueError, match="live Qwen"):
        evaluate(
            [manifest],
            tmp_path / "invalid",
            tmp_path / "cache",
            Model(),
            "guided",
            3,
            1,
            27,
            queue,
        )
    reply = {
        "line": 1,
        "hypothesis": "Constant answer",
        "prediction": "0 versus 4",
        "params": {"input_text": "4\n"},
    }
    monkeypatch.setattr(model, "ask", lambda *args: reply)
    assert run("model")["found"] == {"3-1": "hypothesis"}
    proof = json.loads((tmp_path / "model/cases/3-1.json").read_text())["proposal"]
    assert proof["requested_for"] == "3-1" and proof["reply"] == reply
    assert queue.active()
    queue.db.close()


def test_model_chooses_long_code_block_before_proposing(tmp_path):
    from types import SimpleNamespace

    from harness.guidance import proposal

    source = "def score(x):\n" + "    x += 1\n" * 55 + "    return x\n"
    file = tmp_path / "variant.py"
    file.write_text(source)
    task = SimpleNamespace(
        id="1",
        paths={"1": file},
        statement="Return the integer score",
        reference_path=file,
        grammar=Grammar({"kind": "integer", "value": [1, 5]}),
        history={"1": []},
        hypotheses={"1": set()},
        focus={},
    )
    actions = []

    def ask(action, pair, payload):
        actions.append(action)
        if action == "blocks":
            chosen = payload["blocks"][-1]["id"]
            return {"blocks": [chosen], "purpose": "Final accumulation"}
        assert "56:" in payload["candidate"] and "10:" not in payload["candidate"]
        return {
            "line": 56,
            "prediction": "Value differs",
            "hypothesis": "Accumulation order",
            "params": {"values": [2]},
        }

    data, _ = proposal(
        task, "1", SimpleNamespace(ask=ask), "hypothesis", lambda *args, **kwargs: None
    )
    assert data == b"2\n"
    assert actions == ["blocks", "hypothesis"]
