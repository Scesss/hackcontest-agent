import subprocess
import sys
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "max_subarray"


def test_example_counterexample() -> None:
    counterexample = (EXAMPLE / "input.txt").read_bytes()
    n, *values = map(int, counterexample.split())
    assert 1 <= n <= 20
    assert len(values) == n
    assert all(-100 <= value <= 100 for value in values)

    reference = subprocess.run(
        [sys.executable, "-I", str(EXAMPLE / "reference.py")],
        input=counterexample,
        capture_output=True,
        check=True,
        timeout=5,
    )
    buggy = subprocess.run(
        [sys.executable, "-I", str(EXAMPLE / "buggy.py")],
        input=counterexample,
        capture_output=True,
        check=True,
        timeout=5,
    )

    assert reference.stdout == b"-2\n"
    assert buggy.stdout == b"0\n"
