import io
import json
import subprocess
import sys
from zipfile import ZipFile

import pytest

from harness.enumeration import fibonacci_blocks, fibonacci_bucket_input
from harness.model import DECIMAL_IO, FIBONACCI_SETUP, Model


def test_decimal_setup_reads_and_prints_each_number_independently():
    data = b"\n".join([b"7" * 5000, b"8" * 5000, b"9" * 5001]) + b"\n"
    script = FIBONACCI_SETUP + "\nfor line in sys.stdin.buffer:\n    print(int(line))"
    run = subprocess.run(
        [sys.executable, "-I", "-c", script],
        input=data,
        capture_output=True,
        check=True,
    )
    assert run.stdout == data


@pytest.mark.parametrize(
    "action", ["spec", "enumerate", "direct", "hypothesis", "block_review"]
)
def test_model_receives_decimal_io_guidance_when_relevant(action, monkeypatch):
    model = Model(live=True)
    messages = []

    def capture(request, key, name):
        messages.extend(json.loads(request.data)["messages"])
        return {"choices": [{"message": {"content": "{}"}}]}

    monkeypatch.setattr(model, "_send", capture)
    monkeypatch.setattr("harness.model.token", lambda: "unused")
    for task, general, fib in [
        ("Фибоначчи. Каждое число содержит до 5000 цифр.", True, True),
        ("Multiply two 6000-digit integers.", True, False),
        ("Sum two numbers up to 100.", False, False),
    ]:
        messages.clear()
        model.ask(
            action,
            "1",
            {
                "goal": task,
                "statement": task,
                "request": task,
                "scope": "main",
                "block": "1",
                "declarations": "",
                "code": "1: print(n)",
            },
        )
        prompt = messages[0]["content"]
        assert (DECIMAL_IO in prompt) == general
        assert (FIBONACCI_SETUP in prompt) == fib


def test_fibonacci_partition_includes_header_and_keeps_every_distinct_query():
    terms = [1, 1]
    while (new := sum(terms[-2:])) < 1000:
        terms.append(new)
    stream = io.BytesIO("".join(f"{v}\n" for v in terms).encode())
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as out:
        report = fibonacci_blocks(stream, out, digits=3, max_bytes=26, max_queries=10)
    values = []
    with ZipFile(buffer) as archive:
        for block in report["blocks"]:
            data = archive.read(block["name"])
            count, *rows = map(int, data.splitlines())
            assert count == len(rows) == block["queries"] <= 10
            assert len(data) == block["bytes"] <= 26
            values.extend(rows)
    assert values == terms[1:]
    assert report["terms"] == len(terms)
    assert report["first_excluded_index"] == len(terms)


@pytest.mark.parametrize(
    "query,row,count",
    [("last_hit", b"1304969544928657", 58823), ("short_miss", b"130", 249998)],
)
def test_fibonacci_bucket_inputs_scan_two_elements_and_fill_one_megabyte(
    query, row, count
):
    data, scan = fibonacci_bucket_input(
        {"modulus": 100000, "exponent": 5001, "query": query}
    )
    assert scan["bucket_size"] == scan["largest_bucket_size"] == 2
    assert scan["residue"] == int(row) % 100000
    assert scan["list_comparisons_upper_bound"] == 2 * count
    assert data == f"{count}\n".encode() + (row + b"\n") * count
    assert len(data) <= 1_000_000
    assert len(f"{count + 1}\n") + (len(row) + 1) * (count + 1) > 1_000_000


@pytest.mark.parametrize("raw", [b"1\n1\n", b"1\n2\n", b"1\n1\n2\n3\n5\n8\n13\n"])
def test_incomplete_wrong_or_overlong_sequence_is_rejected(raw):
    with ZipFile(io.BytesIO(), "w") as archive, pytest.raises(ValueError):
        fibonacci_blocks(
            io.BytesIO(raw), archive, digits=1, max_bytes=15, max_queries=5
        )
