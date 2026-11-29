"""Build query blocks from a streamed, independently checked Fibonacci sequence."""

import hashlib
import json
import tempfile
import zipfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from .model import (
    FIBONACCI_DIGITS,
    FIBONACCI_INPUT_BYTES,
    FIBONACCI_SETUP,
    MODEL,
    Model,
    NoModelReply,
)
from .rows import max_repeated_queries
from .sandbox import container

# Buffer the model program's output inside the sandbox before exposing it to the host.
GENERATE = f"""
import resource, shutil, subprocess, sys, tempfile
def limit():
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))
with tempfile.TemporaryFile() as data, tempfile.TemporaryFile() as err:
    result = subprocess.run(
        [sys.executable, '-I', '-B', '-X', 'int_max_str_digits={FIBONACCI_DIGITS + 1}', '/program'],
        stdout=data, stderr=err, timeout=120, preexec_fn=limit)
    if result.returncode:
        err.seek(0)
        sys.stderr.buffer.write(err.read(1500))
        sys.exit(1)
    data.seek(0)
    shutil.copyfileobj(data, sys.stdout.buffer)
"""


def fibonacci_bucket_input(recipe, max_bytes=FIBONACCI_INPUT_BYTES):
    """Reproduce a growing Fibonacci list per residue and pack a full-scan input."""
    modulus, exponent, query = (recipe[k] for k in ("modulus", "exponent", "query"))
    if (
        type(modulus) is not int
        or not 1 <= modulus <= 1_000_000
        or type(exponent) is not int
        or not 1 <= exponent <= FIBONACCI_DIGITS + 1
        or query not in ("last_hit", "short_miss")
    ):
        raise ValueError("Invalid Fibonacci bucket timing recipe")

    buckets = defaultdict(list, {1 % modulus: [(2, 1)]})
    previous = value = 1
    index = 2
    stop = 10**exponent
    while value < stop:
        previous, value = value, previous + value
        index += 1
        buckets[value % modulus].append((index, value))

    index = None
    if query == "last_hit":
        legal = 10**FIBONACCI_DIGITS
        residue, terms = max(
            (
                (residue, terms)
                for residue, terms in buckets.items()
                if terms[-1][1] < legal
            ),
            key=lambda pair: (len(pair[1]), -pair[1][-1][1]),
            default=(None, ()),
        )
        if not terms:
            raise ValueError(
                "The last Fibonacci term of each bucket exceeds the input limit"
            )
        index, value = terms[-1]
    else:
        misses = []
        for residue, terms in buckets.items():
            value = residue
            while any(term == value for _, term in terms):
                value += modulus
            count = max_repeated_queries(len(str(value)), max_bytes)
            misses.append((count * len(terms), len(terms), -value))
        _, _, negative_value = max(misses)
        value = -negative_value
        residue = value % modulus
        terms = buckets[residue]

    row = str(Decimal(value)).encode("ascii")
    count = max_repeated_queries(len(row), max_bytes)
    if count == 0:
        raise ValueError("The byte limit cannot hold one Fibonacci query")
    data = f"{count}\n".encode("ascii") + (row + b"\n") * count
    return data, {
        "query": query,
        "residue": residue,
        "bucket_size": len(terms),
        "largest_bucket_size": max(map(len, buckets.values())),
        "digits": len(row),
        "queries": count,
        "list_comparisons_upper_bound": count * len(terms),
        **({"fibonacci_index": index} if index is not None else {"value": value}),
    }


def fibonacci_blocks(stream, archive, *, digits, max_bytes, max_queries):
    if min(digits, max_queries) < 1 or max_bytes < digits + 3:
        raise ValueError("Block limits must accommodate one complete query")
    bound = 10**digits
    current, following = 1, 1
    terms = distinct = count = 0
    body = bytearray()
    blocks = []

    def flush():
        name = f"block-{len(blocks) + 1:03}.in"
        data = str(count).encode() + b"\n" + body
        archive.writestr(name, data)
        blocks.append({"name": name, "queries": count, "bytes": len(data)})
        body.clear()

    while raw := stream.readline(digits + 2):
        value = raw.removesuffix(b"\n")
        if not (1 <= len(value) <= digits and value.isdigit() and value[:1] != b"0"):
            raise ValueError(f"Invalid decimal term at index {terms + 1}")
        if current >= bound or int(Decimal(value.decode("ascii"))) != current:
            raise ValueError(f"Incorrect Fibonacci term at index {terms + 1}")
        current, following = following, current + following
        terms += 1
        if (
            terms == 2
        ):  # The second 1 is required in the sequence, redundant as a query.
            continue
        line = value + b"\n"
        size = len(str(count + 1)) + 1 + len(body) + len(line)
        if count and (count == max_queries or size > max_bytes):
            flush()
            count = 0
        body.extend(line)
        count += 1
        distinct += 1
    if current < bound:
        raise ValueError("Generator stopped before reaching the digit limit")
    if count:
        flush()
    return {
        "terms": terms,
        "distinct_queries": distinct,
        "last_index": terms - 1,
        "first_excluded_index": terms,
        "indexing": "f[0] = f[1] = 1",
        "first_excluded_digits": digits + 1,
        "max_input_bytes": max_bytes,
        "max_queries_per_block": max_queries,
        "blocks": blocks,
    }


def build_fibonacci_suite(source: Path | None, out: Path, max_bytes: int):
    if not 5003 <= max_bytes <= 1_000_000:
        raise ValueError("Choose an input byte limit from 5003 to 1000000")
    if out.exists():
        raise FileExistsError(f"Output already exists: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as directory:
        staging = Path(directory) / "suite"
        staging.mkdir()
        script = staging / "generate_fibonacci.py"
        if source is None:
            prompt = {
                "request": (
                    "Write a standalone Python Fibonacci generator. Output JSON with a source field. "
                    f"Start with these two lines before any I/O:\n{FIBONACCI_SETUP}\n"
                    "Stream decimal terms beginning 1,1, one per line. "
                    f"Stop before the first term >= 10**{FIBONACCI_DIGITS}. Use two integers and no input files."
                )
            }
            try:
                reply = Model(live=True, budget=2).ask("enumerate", "fibonacci", prompt)
            except NoModelReply as exc:
                raise RuntimeError(str(exc)) from exc
            code = reply.get("source")
            if not isinstance(code, str) or not 0 < len(code.encode()) <= 16384:
                raise ValueError("Qwen must return a short Python source string")
            script.write_text(code)
            proof = {"model": MODEL, "request": prompt, "reply": reply}
            (staging / "qwen.json").write_text(json.dumps(proof, indent=2))
        else:
            script.write_bytes(source.read_bytes())
        with tempfile.TemporaryFile() as stream:
            result = container(
                script, ["python", "-I", "-c", GENERATE], b"", 135, stdout=stream
            )
            if result.returncode:
                raise ValueError(
                    f"Generator failed in Docker: {result.stderr.decode(errors='replace')[:1500]}"
                )
            stream.seek(0)
            with zipfile.ZipFile(
                staging / "fibonacci-blocks.zip",
                "w",
                zipfile.ZIP_DEFLATED,
                compresslevel=3,
            ) as archive:
                report = fibonacci_blocks(
                    stream,
                    archive,
                    digits=FIBONACCI_DIGITS,
                    max_bytes=max_bytes,
                    max_queries=1_000_000,
                )
        report["source_sha256"] = hashlib.sha256(script.read_bytes()).hexdigest()
        (staging / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
        staging.rename(out)
    return report
