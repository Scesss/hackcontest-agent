"""Summarize existing run events without executing programs or contacting services."""

import json
from collections import Counter, defaultdict
from pathlib import Path

from .contest import numeric

PAIR_RUN_VERDICTS = {
    "match",
    "wrong_answer",
    "unknown_checker",
    "compile_error",
    "runtime_error",
    "output_limit",
    "timeout",
    "repeated_timeout",
    "unstable_timeout",
}

DIAGNOSTIC_STAGES = {
    "unsupported_task": "task",
    "no_grammar": "schema",
    "partial_constraints": "schema",
    "unsupported_grammar": "schema",
    "baseline_skipped": "schema",
    "baseline_rejected": "input",
    "model_skip": "model",
    "timing_parser_limit": "execution",
    "block_review_invalid": "model",
    "block_review_unavailable": "model",
    "validator_rejected": "input",
    "reference_error": "reference",
    "reference_sample_mismatch": "reference",
    "checker_rejects_reference": "checker",
}

INPUT_FEEDBACK = {
    "already_checked",
    "invalid_or_repeated_proposal",
    "input_constraints_unconfirmed",
    "input_violates_grammar",
}

MODEL_REASONS = {
    "transport_failure",
    "malformed_response_json",
    "malformed_api_json",
    "truncated_response_json",
    "invalid_response_shape",
}


def pair_id(text):
    problem, _, solution = text.partition("-")
    return f"{numeric(problem)}-{numeric(solution)}"


def explain_run(folder: Path, *, pair: str | None = None):
    problem = pair_id(pair).split("-")[0] if pair is not None else None
    runs = Counter()
    diagnostics = defaultdict(Counter)
    run_pairs = set()
    compared_pairs = set()
    runtime_witness = False
    partial_record = False
    with (folder / "events.jsonl").open("rb") as stream:
        for line in stream:
            try:
                record = json.loads(line)
            except (UnicodeError, ValueError):
                if line.endswith(b"\n"):
                    diagnostics["log"]["invalid_record"] += 1
                else:
                    partial_record = True
                continue
            if not isinstance(record, dict) or not isinstance(record.get("event"), str):
                diagnostics["log"]["invalid_record"] += 1
                continue
            event = record["event"]
            event_pair = record.get("pair")
            if (
                pair is not None
                and event_pair != pair
                and not (event_pair is None and record.get("problem") == problem)
            ):
                continue
            verdict = record.get("verdict")
            if not isinstance(verdict, str):
                verdict = ""
            if event == "run" and isinstance(event_pair, str):
                run_pairs.add(event_pair)
                runs[verdict if verdict in PAIR_RUN_VERDICTS else "unknown"] += 1
                if verdict in ("match", "wrong_answer"):
                    compared_pairs.add(event_pair)
                elif verdict == "unknown_checker":
                    diagnostics["checker"][verdict] += 1
                else:
                    diagnostics["execution"][
                        verdict if verdict in PAIR_RUN_VERDICTS else "unknown"
                    ] += 1
            elif event == "local_witness" and verdict == "runtime_error":
                runtime_witness = True
            elif event == "proposal_feedback" and verdict in INPUT_FEEDBACK:
                diagnostics["input"][verdict] += 1
            elif event == "proposal_feedback" and verdict in {
                "invalid_source_line",
                "invalid_hypothesis_shape",
            }:
                diagnostics["model"][verdict] += 1
            elif event in DIAGNOSTIC_STAGES:
                reason = record.get("model_reason")
                if isinstance(reason, str) and reason in MODEL_REASONS:
                    diagnostics["model"][reason] += 1
                else:
                    diagnostics[DIAGNOSTIC_STAGES[event]][event] += 1

    try:
        summary = json.loads((folder / "summary.json").read_bytes())
    except FileNotFoundError:
        summary = None
    except (UnicodeError, ValueError):
        summary = None
        diagnostics["log"]["invalid_summary"] += 1
    if isinstance(summary, dict):
        totals = {
            k: summary[k]
            for k in ("pairs", "model_requests")
            if type(summary.get(k)) is int and summary[k] >= 0
        }
    else:
        totals = None

    if runtime_witness or runs["wrong_answer"]:
        outcome = "differences_observed"
    elif not run_pairs:
        outcome = "no_pair_runs"
    elif not compared_pairs:
        outcome = "no_comparison_verdict"
    else:
        outcome = "no_differences_observed"
    return {
        "pair": pair,
        "outcome": outcome,
        "pairs_run": len(run_pairs),
        "pairs_compared": len(compared_pairs),
        "run_verdicts": dict(runs),
        "diagnostics": {stage: dict(counts) for stage, counts in diagnostics.items()},
        "partial_record": partial_record,
        "run_totals": totals,
    }
