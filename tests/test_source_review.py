import json

import pytest

from harness.engine import Task, evaluate
from harness.guidance import proposal
from harness.model import OUTPUT_REVIEW, Model
from harness.source import read_model_source


def test_comments_removed_without_changing_literals_or_line_numbers(tmp_path):
    py = tmp_path / "s.py"
    py.write_text(
        "# первый комментарий\n"
        'print("https://host/#fragment") # второй\n'
        's = """строка\n# текст внутри строки\n"""\n'
        "x = 3 // 2\n"
    )
    assert read_model_source(py).splitlines() == [
        "",
        'print("https://host/#fragment") ',
        's = """строка',
        "# текст внутри строки",
        '"""',
        "x = 3 // 2",
    ]
    cpp = tmp_path / "s.cpp"
    cpp.write_text(
        '#define LABEL "/* сохранено */" // drop\n'
        "int/* drop */n = 5'000;\n"
        'const char* s = R"x(" // literal\n/* still literal */)x"; /* drop\nagain */\n'
        "char slash = '/'; // drop \\\ncontinued\n"
        "#include <iostream>\n"
        "#define TWICE (1/* hidden\nstill hidden */+1)\n"
    )
    assert [s.rstrip() for s in read_model_source(cpp).splitlines()] == [
        '#define LABEL "/* сохранено */"',
        "int n = 5'000;",
        'const char* s = R"x(" // literal',
        '/* still literal */)x";',
        "",
        "char slash = '/';",
        "",
        "#include <iostream>",
        "#define TWICE (1 \\",
        "+1)",
    ]


@pytest.mark.parametrize("action", ["direct", "hypothesis"])
def test_agent_receives_clean_source_and_output_contract(tmp_path, monkeypatch, action):
    code = (
        "def emit(n): # CANDIDATE_NOTE\n"
        "    if n == 0: print('#debug')\n"
        "def main():\n"
        "    n = int(input())\n"
        "    emit(n)\n"
        "    print(n)\n"
        "main()\n"
    )
    (tmp_path / "candidate.py").write_text(code)
    (tmp_path / "ref.py").write_text("print(int(input())) # REFERENCE_NOTE\n")
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "reference": "ref.py",
                "solutions": {"1": "candidate.py"},
                "statement": "# Echo\n## Input\nInteger n.\n## Output\nPrint exactly one integer.\n## Examples\n1",
                "compare": {"kind": "tokens"},
            }
        )
    )
    task = Task(manifest, tmp_path)
    model = Model(live=True, budget=8)
    transmissions = []

    def record(request, key, name):
        messages = json.loads(request.data)["messages"]
        prompt = "\n".join(m["content"] for m in messages)
        transmissions.append(name)
        assert "CANDIDATE_NOTE" not in prompt and "REFERENCE_NOTE" not in prompt
        assert "Print exactly one integer." in prompt and OUTPUT_REVIEW in prompt
        if name.startswith("block_review:"):
            start = int(name.rsplit(":L", 1)[1].split("-")[0])
            reply = {
                "line": start,
                "status": "unclear",
                "contract": "echo",
                "reason": "inspect caller",
            }
        elif action == "hypothesis":
            reply = {
                "line": 2,
                "hypothesis": "extra token",
                "prediction": "#debug 0",
                "params": {"input_text": "0\n"},
            }
        else:
            reply = {"input": "0\n"}
        return {"choices": [{"message": {"content": json.dumps(reply)}}]}

    monkeypatch.setattr(model, "_send", record)
    monkeypatch.setattr("harness.model.token", lambda: "dummy")
    result, _ = proposal(task, "1", model, action, lambda *a, **kw: None)
    assert result == b"0\n" and transmissions[-1] == f"{action}:1-1"
    assert any(n.startswith("block_review:") for n in transmissions) == (
        action == "hypothesis"
    )
    assert (tmp_path / "candidate.py").read_text() == code


@pytest.mark.docker
def test_rare_output_branch_checked_under_task_rules(tmp_path):
    reference = "n=int(input())\nprint(n)\n"
    (tmp_path / "ref.py").write_text(reference)
    (tmp_path / "extra.py").write_text(
        "n=int(input())\nif n == 0: print('#debug')\nprint(n)\n"
    )
    (tmp_path / "missing.py").write_text("n=int(input())\nif n != 0: print(n)\n")
    (tmp_path / "control.py").write_text(
        "import sys\nn=int(input())\nif n == 0: print('#debug',file=sys.stderr)\nprint(' ',n)\n"
    )
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "reference": "ref.py",
                "solutions": {"1": "extra.py", "2": "missing.py", "3": "control.py"},
                "statement": "Echo one integer.",
                "grammar": {"kind": "integer", "value": [0, 10]},
                "complete": True,
                "compare": {"kind": "tokens"},
                "samples": [{"input": "1\n", "output": "1\n"}],
            }
        )
    )
    model = Model(budget=1)
    model.replies = {
        "hypothesis:1-1": [
            {
                "line": 2,
                "hypothesis": "debug token on zero",
                "prediction": "#debug 0",
                "params": {"input_text": "0\n"},
            }
        ]
    }
    report = evaluate(
        [manifest], tmp_path / "run", tmp_path / "cache", model, "guided", 0, 1, 0
    )
    assert report["found"] == {"1-1": "hypothesis", "1-2": "hypothesis"}
    assert report["model_requests"] == 1
