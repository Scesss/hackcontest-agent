import json
import zipfile

import pytest

from harness.archive import load_archive
from harness.blocks import focused_source, partition, review_units
from harness.engine import evaluate
from harness.inputs import Grammar
from harness.model import Model, NoModelReply, read_reply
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


def test_independent_cpp_units_keep_overloads_separate():
    source = "#include <vector>\nint limit;\nint f(int x) { return x; }\nint f(int x,int y) { return x+y; }"
    units, declarations = review_units(source, ".cpp")
    assert [u.id for u in units] == ["L3-3", "L4-4"]
    assert "2: int limit;" in declarations
    assert "return" not in declarations


def test_truncated_explanation_only_retains_complete_review_evidence():
    raw = '{"line":9,"status":"ok","contract":"Start is valid.","reason":"FIFO gives shortest distances. Assumes'
    choice = {"finish_reason": "length", "message": {"content": raw}}
    note = read_reply(choice, "block_review")
    assert note["partial_reason"] and note["reason"] == "FIFO gives shortest distances."
    for action, finish, value in [
        ("hypothesis", "length", raw),
        ("block_review", "stop", raw),
        ("block_review", "length", raw.replace("distances.", "distances")),
    ]:
        with pytest.raises(json.JSONDecodeError):
            read_reply({"finish_reason": finish, "message": {"content": value}}, action)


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


def test_legacy_replay_chooses_long_code_block_before_proposing(tmp_path):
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
        task,
        "1",
        SimpleNamespace(ask=ask, supports_block_reviews=lambda pair: False),
        "hypothesis",
        lambda *args, **kwargs: None,
    )
    assert data == b"2\n"
    assert actions == ["blocks", "hypothesis"]


@pytest.mark.parametrize(
    "budget,invalid,expected_notes", [(8, False, 2), (2, False, 1), (4, True, 1)]
)
def test_independent_reviews_through_proposal(
    tmp_path, budget, invalid, expected_notes
):
    from types import SimpleNamespace

    from harness.guidance import proposal

    source = "def first(x):\n    return x+1\ndef last(y):\n    return first(y)\n"
    path = tmp_path / "solution.py"
    path.write_text(source)
    units, _ = review_units(source, ".py")
    assert [(u.start, u.end) for u in units] == [(1, 2), (3, 4)]
    task = SimpleNamespace(
        id="1",
        paths={"1": path},
        statement="Return y",
        reference_path=path,
        grammar=None,
        history={"1": []},
        hypotheses={"1": set()},
        reviews={},
    )
    seen = []

    class ReviewModel(Model):
        def ask(self, action, key, payload):
            self.calls[action] += 1
            if action == "block_review":
                assert "block_reviews" not in payload and "observations" not in payload
                unit = next(u for u in units if key.endswith(":" + u.id))
                assert payload["code"].splitlines() == [
                    f"{i}: {source.splitlines()[i - 1]}"
                    for i in range(unit.start, unit.end + 1)
                ]
                return {
                    "status": "suspect" if unit.start == 1 else "ok",
                    "line": 1 if invalid else unit.end,
                    "contract": "input y",
                    "reason": "returns y+1",
                }
            seen.append(payload)
            return {
                "line": 2,
                "hypothesis": "different result",
                "prediction": "2 versus 1",
                "params": {"input_text": "1\n"},
            }

    model = ReviewModel(live=True, budget=budget)
    events = []
    data, _ = proposal(
        task, "1", model, "hypothesis", lambda event, **fields: events.append(event)
    )
    assert data == b"1\n"
    assert len(seen[0]["block_reviews"]) == expected_notes
    assert len(seen[0]["unreviewed_blocks"]) == 2 - expected_notes
    assert seen[0]["reference"].splitlines()[1] == "A2:     return x+1"
    assert seen[0]["reference_language"] == "Python"
    assert ("block_review_invalid" in events) == invalid
    if expected_notes == 2:
        proposal(task, "1", model, "hypothesis", lambda *args, **kwargs: None)
        assert model.calls["block_review"] == 2


def test_live_synthesis_keeps_author_solution_and_comparison_instructions(monkeypatch):
    from harness.model import AUTHOR_COMPARISON

    model = Model(live=True, budget=1)
    reference = "A1: print(int(input()) // 2)"
    candidate = "5: std::cout << result;"

    def send(request, key, name):
        messages = json.loads(request.data)["messages"]
        payload = json.loads(messages[1]["content"])
        assert AUTHOR_COMPARISON in messages[0]["content"]
        assert payload["reference"] == reference
        assert payload["reference_language"] == "Python"
        assert payload["candidate"] == candidate
        assert payload["language"] == "C++"
        assert payload["block_reviews"] == [{"line": 5, "status": "suspect"}]
        return {"choices": [{"message": {"content": '{"status":"no_case"}'}}]}

    monkeypatch.setattr("harness.model.token", lambda: "unused")
    monkeypatch.setattr(model, "_send", send)
    assert model.ask(
        "hypothesis",
        "1-1",
        {
            "reference": reference,
            "reference_language": "Python",
            "candidate": candidate,
            "language": "C++",
            "block_reviews": [{"line": 5, "status": "suspect"}],
        },
    ) == {"status": "no_case"}


def test_reply_accepts_wrappers_and_preserves_literal_input():
    answer = (
        "<think>reasoning</think>\nHere is the result.\n"
        '```json\n{"params":{"input_text":"10\n20\n"}}\n```'
    )
    choice = {"message": {"content": answer}, "finish_reason": "stop"}
    assert read_reply(choice, "hypothesis")["params"]["input_text"] == "10\n20\n"
    choice["message"]["content"] = answer + "\n```json\n{}\n```"
    with pytest.raises(json.JSONDecodeError):
        read_reply(choice, "hypothesis")
