"""Bounded algebraic probes for inputs that need more than uniform boundaries."""

import re
from itertools import product
from math import isqrt

from .inputs import EXPANDED_INPUT_BYTES

SEGMENT = re.compile(r"\b(?:segments?|отрез\w*)\b", re.IGNORECASE)
INTERSECTION = re.compile(r"\b(?:intersect\w*|пересеч\w*|пересека\w*)\b", re.IGNORECASE)
ZERO_LENGTH = re.compile(
    r"\b(?:zero[- ]length|нулев\w* длин\w*|совпада\w* конц\w*)\b",
    re.IGNORECASE,
)
MINIMUM = re.compile(
    r"\b(?:minim\w*|smallest|least|наименьш\w*|минимальн\w*)\b",
    re.IGNORECASE,
)


def _encode(*lines):
    return ("\n".join(" ".join(map(str, line)) for line in lines) + "\n").encode()


def _word_cases(spec, max_bytes):
    low, high = spec["size"]
    high = min(high, max_bytes - 1, 16_384)
    if high < low:
        return
    letters = tuple(dict.fromkeys(spec["alphabet"]))
    first, last = letters[0], letters[-1]
    for n in sorted({low, max(low, 2), max(low, 3), max(low, 4), high}):
        if low <= n <= high:
            yield "word_uniform", _encode((first * n,))
            yield (
                "word_single_change",
                _encode((first * (n // 2) + last + first * (n - n // 2 - 1),)),
            )

    # A fundamental block can itself have a shorter border even though that
    # border does not describe a period of the complete word.
    for leading, trailing in ((2, 1), (1, 2), (1, 1), (3, 1), (1, 3)):
        block = first * leading + last + first * trailing
        repeats = max(2, (low + len(block) - 1) // len(block))
        whole = block * repeats
        if len(whole) <= high:
            yield "word_bordered_repetition", _encode((whole,))
            if len(whole) > low:
                yield "word_incomplete_repetition", _encode((whole[:-1],))
    for n in range(low, min(high, 5) + 1):
        for letters_in_word in product(letters[:2], repeat=n):
            yield "word_small_alphabet", _encode(("".join(letters_in_word),))


def _integer_cases(spec):
    low, high = spec["value"]
    values = [*range(low, min(low + 15, high) + 1), 0, high - 1, high]
    root = isqrt(max(abs(low), abs(high)))
    for base in (2, 3, 7, 31, 100, root):
        square = base * base
        values.extend((square - 1, square, square + 1, -square, -square + 1))
    for n in values:
        if low <= n <= high:
            yield "integer_small_or_square_neighbor", _encode((n,))


def _array_cases(spec):
    low, high = spec["value"]
    lo_size, hi_size = spec["size"]
    alphabet = sorted({low, high, *(v for v in (-1, 0, 1) if low <= v <= high)})
    negative = max(low, min(high, -1))
    positive = max(low, min(high, 1))
    if lo_size <= 3 <= hi_size:
        for values in (
            (positive, negative, positive),
            (negative, positive, positive),
            (positive, positive, negative),
        ):
            yield "array_signed_endpoints", _encode((3,), values)
    for size in range(lo_size, min(hi_size, 3) + 1):
        for values in product(alphabet, repeat=size):
            yield "array_small_alphabet", _encode((size,), values)


def _is_scalar(field):
    return field.get("type", "int") == "int" and field.get("count", 1) == 1


def _quotient_rows(sections, statement):
    if len(sections) != 2 or not MINIMUM.search(statement):
        return
    header, row = sections
    if (
        header.get("repeat", 1) != 1
        or row.get("repeat", 1) != 1
        or len(header["fields"]) != 2
        or len(row["fields"]) != 1
    ):
        return
    size, budget = header["fields"]
    values = row["fields"][0]
    size_ref = "$" + size["name"]
    if not (
        _is_scalar(size)
        and _is_scalar(budget)
        and budget["min"] == size_ref
        and values.get("type", "int") == "int"
        and values.get("count") == size_ref
        and type(budget["max"]) is int
        and type(size["min"]) is int
        and type(size["max"]) is int
        and type(values["min"]) is int
        and type(values["max"]) is int
        and values["min"] >= 1
    ):
        return

    low, high = values["min"], values["max"]
    choices = tuple(dict.fromkeys((low, min(low + 1, high), min(low + 2, high), high)))
    sizes = [n for n in range(size["min"], min(size["min"] + 2, size["max"], 64) + 1)]
    for n in sizes:
        if n < 1:
            continue
        uniform = [(value,) * n for value in choices]
        mixed = [
            *uniform,
            (low,) * (n - 1) + (min(low + 2, high),),
            (high,) + (low,) * (n - 1),
        ]
        for piles in mixed:
            for limit in dict.fromkeys((n, n + 1, n + 2, sum(piles) - 1, sum(piles))):
                if n <= limit <= budget["max"]:
                    yield "quotient_budget_boundary", _encode((n, limit), piles)


def _row_coordinate_bounds(fields, width):
    if (
        len(fields) == 1
        and fields[0].get("count") == width
        and fields[0].get("type", "int") == "int"
    ):
        fields = fields * width
    elif len(fields) != width or not all(_is_scalar(field) for field in fields):
        return None
    if not all(type(field[key]) is int for key in ("min", "max") for field in fields):
        return None
    return max(f["min"] for f in fields), min(f["max"] for f in fields)


def _segment_layout(sections):
    if len(sections) == 1:
        row = sections[0]
        repeats = row.get("repeat", 1)
        if repeats not in (1, 2):
            return None
        bounds = _row_coordinate_bounds(row["fields"], 8 // repeats)
        return (bounds, repeats, None) if bounds else None
    if len(sections) == 2:
        header, row = sections
        fields = header["fields"]
        if (
            header.get("repeat", 1) != 1
            or len(fields) != 1
            or not _is_scalar(fields[0])
        ):
            return None
        count = fields[0]
        if (
            row.get("repeat") != "$" + count["name"]
            or not all(type(count[key]) is int for key in ("min", "max"))
            or not max(1, count["min"]) <= min(count["max"], 16)
        ):
            return None
        bounds = _row_coordinate_bounds(row["fields"], 8)
        return (bounds, 1, max(1, count["min"])) if bounds else None
    return None


def segment_probes_apply(grammar, statement):
    return bool(
        grammar
        and grammar.spec["kind"] == "rows"
        and SEGMENT.search(statement)
        and INTERSECTION.search(statement)
        and _segment_layout(grammar.spec["sections"])
    )


def segment_cases(grammar, statement, *, max_bytes=EXPANDED_INPUT_BYTES):
    """Build small exact segment configurations in the declared record format."""
    if not segment_probes_apply(grammar, statement):
        return
    (low, high), lines, count = _segment_layout(grammar.spec["sections"])
    center = (low + high) // 2
    shapes = (
        ("segment_fractional_crossing", (0, 0, 2, 1), (1, 0, 1, 2)),
        ("segment_fractional_x_crossing", (0, 0, 1, 2), (0, 1, 2, 1)),
        ("segment_touch", (-1, -1, 0, 0), (0, 0, 1, -1)),
        ("segment_collinear_touch", (-1, -1, 0, 0), (0, 0, 1, 1)),
        ("segment_cross", (-1, -1, 1, 1), (-1, 1, 1, -1)),
        ("segment_lines_cross_outside", (-1, 0, 1, 0), (0, 1, 0, 2)),
        ("segment_collinear_overlap", (-1, -1, 1, 1), (0, 0, 2, 2)),
        ("segment_oblique_overlap", (-2, -1, 2, 1), (0, 0, 2, 1)),
        ("segment_collinear_disjoint", (-2, 0, -1, 0), (0, 0, 2, 0)),
    )
    if ZERO_LENGTH.search(statement):
        shapes += (
            ("segment_point_on_edge", (0, 0, 0, 0), (-1, -1, 1, 1)),
            ("segment_point_off_edge", (0, 1, 0, 1), (-1, -1, 1, 1)),
        )
    if re.search(
        r"endpoints?.{0,30}any order|конц.{0,60}в любом порядке",
        statement,
        re.IGNORECASE,
    ):
        shapes += (("segment_reversed_overlap", (2, 1, -2, -1), (2, 1, 0, 0)),)
    for name, first, second in shapes:
        a = tuple(center + x for x in first)
        b = tuple(center + x for x in second)
        data = _encode(a, b) if lines == 2 else _encode(a + b)
        if count is not None:
            data = _encode((count,)) + data * count
        if len(data) <= max_bytes and grammar.valid(data, expanded=True):
            yield name, data


def _coordinate_bounds(sections):
    layout = _segment_layout(sections)
    if layout and layout[1:] == (2, None):
        return layout[0]
    return None


def _segment_rows(sections, statement):
    """Use closed segment configurations and integer near-collinearity."""
    if not SEGMENT.search(statement) or not INTERSECTION.search(statement):
        return
    bounds = _coordinate_bounds(sections)
    if not bounds:
        return
    low, high = bounds
    if high - low < 2:
        return
    center = (low + high) // 2

    def orient(*values):
        return tuple(center + value for value in values)

    for name, first, second in (
        ("segment_touch", (-1, -1, 0, 0), (0, 0, 1, 1)),
        ("segment_collinear_overlap", (-1, -1, 1, 1), (0, 0, 1, 1)),
        ("segment_parallel", (-1, -1, 0, 0), (0, -1, 1, 0)),
        ("segment_one_sided", (-1, -1, -1, 1), (0, 0, 1, 0)),
        ("segment_cross", (-1, -1, 1, 1), (-1, 1, 1, -1)),
    ):
        yield name, _encode(orient(*first), orient(*second))
    if ZERO_LENGTH.search(statement):
        yield "segment_equal_points", _encode(orient(0, 0, 0, 0), orient(0, 0, 0, 0))
        yield "segment_separate_points", _encode(orient(0, 0, 0, 0), orient(0, 1, 0, 1))

    max_radius = min(high - center, center - low)
    # The long segment passes within 1 / (2r) of an integer point. Near
    # r = 2**26 its determinant products can exceed binary64's exact range.
    for radius in dict.fromkeys(
        (min(max_radius, 2**26), max_radius, min(max_radius, 2**16))
    ):
        if radius < 2:
            continue
        diagonal = orient(-radius, -radius + 1, radius, radius)
        x = radius - 1
        yield (
            "segment_nearly_collinear_disjoint",
            _encode(orient(x, x - 1, x, x), diagonal),
        )
        yield (
            "segment_nearly_collinear_crossing",
            _encode(orient(x, x, x, x + 1), diagonal),
        )


def exhaustive_cases(grammar, statement, *, limit=32, max_bytes=EXPANDED_INPUT_BYTES):
    """Yield independently derived, grammar-valid mathematical edge cases."""
    kind = grammar.spec["kind"]
    if limit < 1 or max_bytes < 1:
        return
    if kind == "word":
        candidates = _word_cases(grammar.spec, max_bytes)
    elif kind == "integer":
        candidates = _integer_cases(grammar.spec)
    elif kind == "array":
        candidates = _array_cases(grammar.spec)
    elif kind == "rows":
        sections = grammar.spec["sections"]
        if SEGMENT.search(statement) and INTERSECTION.search(statement):
            candidates = _segment_rows(sections, statement)
        else:
            candidates = _quotient_rows(sections, statement)
    else:
        return

    seen = set()
    count = grammar.spec.get("cases", (1, 1))[0]
    if count > 64:
        return
    for name, data in candidates:
        if "cases" in grammar.spec:
            if len(data) * count + len(str(count)) + 1 > max_bytes:
                continue
            data = _encode((count,)) + data * count
        if (
            len(data) > max_bytes
            or data in seen
            or not grammar.valid(data, expanded=True)
        ):
            continue
        seen.add(data)
        yield name, data
        if len(seen) >= limit:
            return
