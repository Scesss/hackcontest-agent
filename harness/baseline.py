"""Build numeric inputs at the upper boundaries declared by a task."""

from functools import lru_cache
from math import isqrt

from .inputs import EXPANDED_INPUT_BYTES
from .rows import bound

BOUNDARY_KINDS = ("maximum", "prime", "square")
# These Miller–Rabin bases are deterministic below the first counterexample
# computed by Sorenson and Webster (https://arxiv.org/abs/1509.00864).
PRIME_BASES = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)
PRIME_PROOF_LIMIT = 318_665_857_834_031_151_167_461


def _is_prime(n):
    for p in PRIME_BASES:
        if n % p == 0:
            return n == p
    odd, shifts = n - 1, 0
    while odd % 2 == 0:
        odd //= 2
        shifts += 1
    for p in PRIME_BASES:
        residue = pow(p % n, odd, n)
        if residue in (1, n - 1):
            continue
        for _ in range(shifts - 1):
            residue = residue * residue % n
            if residue == n - 1:
                break
        else:
            return False
    return True


@lru_cache(maxsize=128)
def _value(kind, low, high):
    if low > high:
        raise ValueError("empty field interval")
    if kind == "square" and high > 0:
        square = isqrt(high - 1) ** 2
        if square >= low:
            return square
    if kind == "prime" and 2 < high <= PRIME_PROOF_LIMIT:
        for candidate in range(high - 1, max(low, 2) - 1, -1):
            if _is_prime(candidate):
                return candidate
    return high


def _append(output, block, count=1):
    if count < 0:
        raise ValueError("negative repeat or field count")
    if len(output) + len(block) * count > EXPANDED_INPUT_BYTES:
        raise ValueError("maximum input exceeds the local 4 MiB limit")
    output.extend(block * count)


def _numeric_rows(spec, kind, output):
    sections = spec["sections"]
    dimensions = {
        value[1:]
        for section in sections
        for value in (
            section.get("repeat"),
            *(f.get("count") for f in section["fields"]),
        )
        if isinstance(value, str) and value.startswith("$")
    }
    names = {}
    for section in sections:
        repeat = bound(section.get("repeat", 1), names)
        if not 0 <= repeat <= EXPANDED_INPUT_BYTES:
            raise ValueError("row count does not fit the local input limit")
        for _ in range(repeat):
            row = bytearray()
            for field in section["fields"]:
                if field.get("type", "int") != "int":
                    raise ValueError("only numeric rows are supported")
                count = bound(field.get("count", 1), names)
                low = bound(field["min"], names)
                high = bound(field["max"], names)
                strategy = "maximum" if field["name"] in dimensions else kind
                value = _value(strategy, low, high)
                _append(row, f"{value} ".encode("ascii"), count)
                if count == 1:
                    names[field["name"]] = value
            _append(output, row.rstrip() + b"\n")


def _scalar_cases(spec, kind, output):
    is_array = spec["kind"] == "array"
    low, high = spec["value"]
    min_size, size = spec.get("size", (1, 1))
    min_cases, cases = spec.get("cases", (1, 1))
    distinct = spec.get("distinct", False)
    if distinct:
        size = min(size, high - low + 1)
    remaining = spec.get("total_size", size * cases)
    size = min(size, remaining - (min_cases - 1) * min_size)
    if size < min_size:
        raise ValueError("size and case limits have no common valid input")
    if min_size:
        cases = min(cases, 1 + (remaining - size) // min_size)
    if cases > EXPANDED_INPUT_BYTES:
        raise ValueError("case count does not fit the local input limit")
    if "cases" in spec:
        _append(output, f"{cases}\n".encode("ascii"))

    value = _value(kind, low, high)
    if not is_array:
        _append(output, f"{value}\n".encode("ascii"), cases)
        return
    for i in range(cases):
        n = min(size, remaining - (cases - i - 1) * min_size)
        remaining -= n
        _append(output, f"{n}\n".encode("ascii"))
        if n == 0:
            _append(output, b"\n")
            continue
        if distinct:
            # Top n legal distinct values. Uniform prime/square cases require repeats.
            if n > EXPANDED_INPUT_BYTES // 2:
                raise ValueError("distinct values do not fit the local input limit")
            for item in range(high - n + 1, high):
                _append(output, f"{item} ".encode("ascii"))
            _append(output, f"{high}\n".encode("ascii"))
        else:
            _append(output, f"{value} ".encode("ascii"), n - 1)
            _append(output, f"{value}\n".encode("ascii"))


def boundary_input(grammar, kind):
    """Return the deterministic stdin for one boundary strategy."""
    spec = grammar.spec
    output = bytearray()
    if spec["kind"] == "rows":
        _numeric_rows(spec, kind, output)
    elif spec["kind"] in ("array", "integer"):
        _scalar_cases(spec, kind, output)
    else:
        raise ValueError("this grammar has no numeric boundary strategy")
    return bytes(output)
