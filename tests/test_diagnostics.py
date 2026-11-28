import json
import subprocess
import sys

from harness.diagnostics import explain_run


def write_events(folder, *records):
    path = folder / "events.jsonl"
    path.write_text("".join(json.dumps(record) + "\n" for record in records))
    return path


def test_explain_run_reports_pair_and_problem_diagnostics(tmp_path):
    write_events(
        tmp_path,
        {"event": "partial_constraints", "problem": "1", "reason": "sensitive"},
        {"event": "no_grammar", "problem": "2"},
        {
            "event": "model_skip",
            "pair": "1-1",
            "detail": "sensitive",
            "model_reason": "transport_failure",
        },
        {"event": "model_skip", "pair": "1-1", "model_reason": "sensitive"},
        {"event": "model_skip", "pair": "1-2"},
        {"event": "reference_error", "problem": "1", "detail": "sensitive"},
        {
            "event": "proposal_feedback",
            "pair": "1-1",
            "verdict": "input_violates_grammar",
            "proposal": {"input_text": "sensitive"},
        },
        {"event": "run", "pair": "1-1", "verdict": "unknown_checker"},
        {"event": "run", "pair": "1-1", "verdict": "runtime_error"},
        {"event": "run", "pair": "1-1", "verdict": "sensitive"},
        {"event": "run", "pair": "1-2", "verdict": "wrong_answer"},
        {"event": "run", "pair": "2-1", "verdict": "match"},
    )
    (tmp_path / "summary.json").write_text(
        json.dumps(
            {
                "pairs": 3,
                "model_requests": 5,
                "skipped_tasks": {"sensitive": "sensitive"},
            }
        )
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "harness",
            "explain-run",
            str(tmp_path),
            "--pair",
            "1-1",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "sensitive" not in result.stdout
    report = json.loads(result.stdout)
    assert report == {
        "pair": "1-1",
        "outcome": "no_comparison_verdict",
        "pairs_run": 1,
        "pairs_compared": 0,
        "run_verdicts": {"unknown_checker": 1, "runtime_error": 1, "unknown": 1},
        "diagnostics": {
            "schema": {"partial_constraints": 1},
            "model": {"transport_failure": 1, "model_skip": 1},
            "reference": {"reference_error": 1},
            "input": {"input_violates_grammar": 1},
            "checker": {"unknown_checker": 1},
            "execution": {"runtime_error": 1, "unknown": 1},
        },
        "partial_record": False,
        "run_totals": {"pairs": 3, "model_requests": 5},
    }
    assert explain_run(tmp_path)["outcome"] == "differences_observed"
    assert explain_run(tmp_path, pair="2-1")["outcome"] == "no_differences_observed"


def test_explain_open_run_after_partial_record(tmp_path):
    path = write_events(tmp_path, {"event": "no_grammar", "problem": "1"})
    with path.open("ab") as stream:
        stream.write(b'{"event":"model_skip","detail":"\xd0')
    report = explain_run(tmp_path)
    assert report["pairs_run"] == 0
    assert report["outcome"] == "no_pair_runs"
    assert report["run_totals"] is None
    assert report["partial_record"]
    assert report["diagnostics"] == {"schema": {"no_grammar": 1}}
