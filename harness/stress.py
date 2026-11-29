"""Local differential QA with a bounded Python or C++ generator and oracle."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .contest import save, write
from .engine import Task
from .sandbox import Program

MAX_CASES = 64
MAX_SOURCE_BYTES = 16 * 1024
MAX_INPUT_BYTES = 4 * 1024
GENERATOR_SECONDS = 2
COMPARISON = {True: "match", False: "wrong_answer", None: "unknown_checker"}


def _load_cases(output, max_cases):
    try:
        payload = json.loads(output)
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict) or payload.keys() != {"cases"}:
        return None
    cases = payload["cases"]
    return cases if isinstance(cases, list) and 1 <= len(cases) <= max_cases else None


def _check_case(task, data, brute_output):
    if task.validator:
        valid = task.validator.run(data, task.seconds)
        if valid.status != "ok":
            status = (
                "validator_rejected"
                if valid.status == "runtime_error" and valid.code and valid.code > 0
                else "validator_error"
            )
            return {"status": status, "validator_status": valid.status}
    elif (
        task.meta.get("validator_unavailable") or not task.complete or not task.grammar
    ):
        return {"status": "input_constraints_unconfirmed"}
    elif not task.grammar.valid(data):
        return {"status": "input_violates_grammar"}

    official = task.reference.run(data, task.seconds)
    if official.status != "ok":
        return {"status": "reference_error", "reference_status": official.status}
    published = task.sample_answers.get(data)
    if published is not None and task.same(data, published, official.output) is False:
        return {"status": "reference_sample_mismatch"}
    if task.checker:
        checker_accepts_reference = task.same(data, official.output, official.output)
        if checker_accepts_reference is not True:
            status = (
                "checker_rejects_reference"
                if checker_accepts_reference is False
                else "unknown_checker"
            )
            return {"status": status}

    brute_agrees = task.same(data, official.output, brute_output)
    if brute_agrees is not True:
        return {
            "status": "oracle_disagrees"
            if brute_agrees is False
            else "unknown_checker",
        }

    verdicts = {}
    for sid, candidate in task.programs.items():
        result = candidate.run(data, task.seconds)
        verdicts[f"{task.id}-{sid}"] = (
            COMPARISON[task.same(data, official.output, result.output)]
            if result.status == "ok"
            else result.status
        )
    return {"status": "checked", "candidates": verdicts}


def _evaluate_cases(task, cases):
    seen = set()
    checked = set()
    results = []
    for index, case in enumerate(cases, 1):
        record = {"index": index, "status": "invalid_case"}
        results.append(record)
        if (
            not isinstance(case, dict)
            or case.keys() != {"input", "expected"}
            or not isinstance(case["input"], str)
            or not isinstance(case["expected"], str)
        ):
            continue
        try:
            data = case["input"].encode()
            case["expected"].encode()
        except UnicodeEncodeError:
            continue
        if not 1 <= len(data) <= MAX_INPUT_BYTES:
            continue
        digest = hashlib.sha256(data).hexdigest()
        record.update(sha256=digest)
        key = (digest, case["expected"])
        if digest in checked or key in seen:
            record["status"] = "duplicate"
            continue
        seen.add(key)
        record.update(_check_case(task, data, case["expected"]))
        if record["status"] == "checked":
            checked.add(digest)
    return results


def run_stress(manifest: Path, source: Path, out: Path, *, max_cases: int):
    """Compare small generated cases after validating both input and oracle output."""
    if type(max_cases) is not int or not 1 <= max_cases <= MAX_CASES:
        raise ValueError(f"Stress max_cases must be in 1..{MAX_CASES}")
    if out.exists():
        raise FileExistsError(f"Stress output already exists: {out}")
    suffix = source.suffix.lower()
    if suffix not in {".py", ".cpp", ".cc", ".cxx"}:
        raise ValueError("Stress generator must be Python or C++ source")
    if not source.is_file():
        raise ValueError("Stress generator must be a regular file")
    with source.open("rb") as stream:
        program = stream.read(MAX_SOURCE_BYTES + 1)
    if not 1 <= len(program) <= MAX_SOURCE_BYTES:
        raise ValueError(f"Stress generator must contain 1..{MAX_SOURCE_BYTES} bytes")

    with TemporaryDirectory(prefix="hc-stress-") as temporary:
        workspace = Path(temporary)
        staged = workspace / f"generator{suffix}"
        staged.write_bytes(program)
        generator = Program(staged, workspace / "cache")
        result = generator.run(b"", GENERATOR_SECONDS)
        status = result.status
        cases = []
        parsed = []
        if status == "ok":
            parsed = _load_cases(result.output, max_cases)
            if parsed is None:
                status = "invalid_output"
            else:
                task = Task(manifest, workspace / "cache")
                task.prepare(None, lambda *args, **kwargs: None)
                cases = _evaluate_cases(task, parsed)
    report = {
        "generator_status": status,
        "checked_cases": sum(record["status"] == "checked" for record in cases),
        "wrong_answer_pairs": sorted(
            {
                pair
                for record in cases
                for pair, verdict in record.get("candidates", {}).items()
                if verdict == "wrong_answer"
            }
        ),
        "cases": cases,
    }
    out.mkdir(parents=True, exist_ok=False)
    saved = set()
    for record in cases:
        for pair, verdict in record.get("candidates", {}).items():
            if verdict != "wrong_answer" or pair in saved:
                continue
            case = parsed[record["index"] - 1]
            write(out / "cases" / (pair + ".in"), case["input"].encode())
            saved.add(pair)
    save(out / "summary.json", report)
    return report
