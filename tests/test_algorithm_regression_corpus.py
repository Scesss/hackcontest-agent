import json
import subprocess
import sys
from pathlib import Path

import pytest

from harness.inputs import Grammar

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def run(path, data):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(path)],
        input=data,
        check=True,
        capture_output=True,
        timeout=5,
    ).stdout.split()


@pytest.mark.parametrize(
    ("corpus", "problem"),
    [("algorithm_regression", problem) for problem in range(101, 111)]
    + [("algorithm_challenge", problem) for problem in range(201, 211)]
    + [("algorithm_holdout", problem) for problem in range(301, 305)]
    + [("algorithm_holdout2", problem) for problem in range(305, 307)],
)
def test_samples_and_legal_witnesses(corpus, problem):
    folder = EXAMPLES / corpus / str(problem)
    manifest = json.loads((folder / "problem.json").read_text())
    witnesses = json.loads((folder / "witnesses.json").read_text())
    expected_ids = set(map(str, range(1, 6)))
    assert set(witnesses) == set(manifest["solutions"]) == expected_ids

    def validate(data):
        if manifest.get("complete"):
            assert Grammar(manifest["grammar"]).valid(data, expanded=True)
        if "validator" in manifest:
            run(folder / manifest["validator"], data)

    reference = folder / manifest["reference"]
    for sample in manifest["samples"]:
        data = sample["input"].encode()
        validate(data)
        expected = run(reference, data)
        assert expected == sample["output"].encode().split()
        for name in manifest["solutions"].values():
            assert run(folder / name, data) == expected

    for variant, stdin in witnesses.items():
        data = stdin.encode()
        validate(data)
        assert run(reference, data) != run(
            folder / manifest["solutions"][variant], data
        )
