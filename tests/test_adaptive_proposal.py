import json

from harness.contest import statement_time_limit
from harness.engine import Task, compare, evaluate
from harness.model import Model
from harness.sandbox import Program, Result


def test_retry_tests_legal_neighbors_without_another_model_request(
    tmp_path, monkeypatch
):
    for name in ("author.py", "candidate.py"):
        (tmp_path / name).write_text("print(input())\n")
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "7",
                "statement": "Count distinct letters in a three-character string.",
                "grammar": {"kind": "word", "size": [3, 3], "alphabet": "abc"},
                "complete": True,
                "compare": {"kind": "tokens"},
                "reference": "author.py",
                "solutions": {"1": "candidate.py"},
            }
        )
    )

    def run(program, data, seconds):
        word = data.decode().strip()
        if program.path.name == "candidate.py":
            return Result("ok", str(len(word)))
        return Result("ok", str(len(set(word))))

    monkeypatch.setattr(Program, "run", run)

    class Stub(Model):
        def ask(self, action, pair, payload):
            self.calls[f"{action}:{pair}"] += 1
            return {
                "line": 99,
                "hypothesis": "The candidate counts positions as distinct letters.",
                "prediction": "A repeated letter will increase only the candidate answer.",
                "params": {"input_text": "abc\n"},
            }

    out = tmp_path / "run"
    report = evaluate(
        [manifest],
        out,
        tmp_path / "cache",
        Stub(live=True, budget=1, iterative_review=True),
        "guided",
        0,
        1,
        27,
        deterministic_first=True,
    )
    assert report["found"] == {"7-1": "hypothesis"}
    assert report["model_requests"] == 1
    proof = json.loads((out / "cases/7-1.json").read_text())
    assert proof["proposal"]["probe"].startswith("near_qwen_")
    assert proof["proposal"]["reply"]["params"]["input_text"] == "abc\n"


def test_reads_only_explicit_time_limit_headers():
    assert (
        statement_time_limit("Лимиты соревнования: 2 секунды CPU, 256 МиБ памяти.") == 2
    )
    assert statement_time_limit("**Ограничение времени:** 750 мс\n\n# Задача") == 0.75
    assert statement_time_limit("Time limit per test: 1.5 seconds") == 1.5
    assert statement_time_limit("Каждый рабочий выполняет задание 2 секунды") is None


def test_learned_spec_repairs_wrong_comparison_without_scoring_a_different_witness(
    tmp_path,
):
    source = tmp_path / "author.py"
    source.write_text("print(1)\n")
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "7",
                "statement": "Print the minimum cost, then print any valid solution.",
                "reference": source.name,
                "solutions": {"1": source.name},
                "samples": [{"input": "1\n", "output": "1.0\n2 3\n"}],
            }
        )
    )
    calls = []

    class Stub(Model):
        def ask(self, action, key, payload):
            calls.append(dict(payload))
            return {
                "grammar": {"kind": "integer", "value": [1, 3]},
                "complete": True,
                "compare": {
                    "kind": "float" if len(calls) == 1 else "float_objective",
                    "abs": 1e-6,
                    "rel": 0,
                },
            }

    task = Task(manifest, tmp_path / "cache")
    task.prepare(Stub(iterative_review=True), lambda *args, **kwargs: None)
    assert len(calls) == 2 and "schema_error" in calls[1]
    assert calls[0]["sample_outputs"] == ["1.0\n2 3\n"]
    assert compare(task.rule, "1.0\n2 3", "1.0000001\n3 2") is True
    assert compare(task.rule, "1.0\n2 3", "1.001\n3 2") is False
