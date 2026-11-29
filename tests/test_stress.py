import json
import subprocess
import sys

import pytest

from harness.stress import run_stress


@pytest.fixture
def stress_problem(tmp_path):
    (tmp_path / "ref.py").write_text("print(int(input()))\n")
    (tmp_path / "candidate.py").write_text("print(int(input()) + 1)\n")
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "reference": "ref.py",
                "solutions": {"1": "candidate.py"},
                "statement": "Read one integer in 1..2 and print it.",
                "grammar": {"kind": "integer", "value": [1, 2]},
                "complete": True,
                "compare": {"kind": "tokens"},
            }
        )
    )
    return manifest


@pytest.mark.docker
def test_stress_only_compares_after_confirming_generator_oracle(
    stress_problem, tmp_path
):
    source = tmp_path / "generator.py"
    cases = [
        {"input": "1\n", "expected": "1\n"},
        {"input": "2\n", "expected": "3\n"},
        {"input": "3\n", "expected": "3\n"},
        {"input": "1\n", "expected": "1\n"},
        {"input": "", "expected": ""},
        {"input": "2\n", "expected": "2\n"},
    ]
    source.write_text(f"print({json.dumps(json.dumps({'cases': cases}))})\n")
    out = tmp_path / "stress"
    report = run_stress(stress_problem, source, out, max_cases=6)
    assert [record["status"] for record in report["cases"]] == [
        "checked",
        "oracle_disagrees",
        "input_violates_grammar",
        "duplicate",
        "invalid_case",
        "checked",
    ]
    assert report["cases"][0]["candidates"] == {"1-1": "wrong_answer"}
    assert report["checked_cases"] == 2
    assert report["wrong_answer_pairs"] == ["1-1"]
    assert sorted(p.name for p in out.iterdir()) == ["cases", "summary.json"]
    assert (out / "cases" / "1-1.in").read_bytes() == b"1\n"
    assert json.loads((out / "summary.json").read_text()) == report


@pytest.mark.docker
def test_stress_cli_accepts_cpp_generator(stress_problem, tmp_path):
    source = tmp_path / "generator.cpp"
    source.write_text(
        "#include <iostream>\nint main() { std::cout << "
        'R"({"cases":[{"input":"1\\n","expected":"1\\n"}]})"; }\n'
    )
    out = tmp_path / "stress"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "harness",
            "stress",
            str(stress_problem),
            "--source",
            str(source),
            "--out",
            str(out),
            "--max-cases",
            "4",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=80,
    )
    report = json.loads((out / "summary.json").read_text())
    assert json.loads(result.stdout)["wrong_answer_pairs"] == ["1-1"]
    assert report["generator_status"] == "ok"
