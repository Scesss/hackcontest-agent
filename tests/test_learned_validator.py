import time

import pytest

from harness import learned_validator

NUMERIC_VALIDATOR = r'''
"""Accept a single decimal digit."""
from __future__ import annotations
import re

MAXIMUM: int = 9

def validate(data: bytes) -> bool:
    return re.fullmatch(rb"[1-9]\n", data) is not None and MAXIMUM == 9
'''


def qualify(source, tmp_path, **kwargs):
    return learned_validator.build_learned_validator(
        source,
        [b"2\n", b"3\n"],
        tmp_path / "candidate",
        tmp_path / "cache",
        seconds=1.0,
        **kwargs,
    )


def test_persist_only_calibrated_validator_and_enforce_explicit_return(tmp_path):
    program = qualify(NUMERIC_VALIDATOR, tmp_path)
    assert program is not None
    assert program.run(b"9\n", 1).status == "ok"
    rejected = program.run(b"10\n", 1)
    assert (rejected.status, rejected.code) == (
        "runtime_error",
        learned_validator.REJECTED,
    )
    assert list((tmp_path / "candidate").iterdir()) == [program.path]


@pytest.mark.parametrize(
    "source",
    [
        "def validate(data):\n    return True\n",
        "def validate(data):\n    return 1\n",
        "def validate(data):\n    return int(data) > 0\n",
        "def validate(data):\n    return data == b'2\\n'\n",
    ],
)
def test_reject_overpermissive_crashing_or_example_incomplete_validators(
    source, tmp_path
):
    assert qualify(source, tmp_path) is None
    assert list((tmp_path / "candidate").iterdir()) == []


@pytest.mark.parametrize(
    "source",
    [
        "def validate(data) return True",
        "import os\ndef validate(data): return True",
        "import re\nLOOKUP = re.compile('test')\ndef validate(data): return True",
        "ALLOWED = set()\ndef validate(data): return bool(data)",
        "def validate(data): return open('input').read() == ''",
        "def validate(data, backup): return True",
        "# " + "x" * (12 * 1024),
    ],
)
def test_unsafe_or_malformed_proposals_never_enter_the_sandbox(
    source, monkeypatch, tmp_path
):
    def fail(*args, **kwargs):
        pytest.fail("disallowed source entered the sandbox")

    monkeypatch.setattr(learned_validator, "Program", fail)
    assert qualify(source, tmp_path) is None
    assert not (tmp_path / "candidate").exists()


def test_expired_deadline_prevents_launch(tmp_path):
    assert qualify(NUMERIC_VALIDATOR, tmp_path, deadline=time.monotonic() - 1) is None
    assert not (tmp_path / "candidate").exists()
