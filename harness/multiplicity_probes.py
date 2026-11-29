"""Exercise modular counts of strictly increasing matches between two arrays."""

import re

COUNT_WAYS = re.compile(
    r"\b(?:число\s+способов|количество\s+способов|how\s+many\s+ways"
    r"|(?:number|count)\s+of\s+(?:distinct\s+)?ways|count\s+ways)\b",
    re.IGNORECASE,
)
MODULO = re.compile(r"\b(?:по\s+модулю|modulo|mod\s*[$(0-9])", re.IGNORECASE)
STRICT = re.compile(r"\b(?:строго\s+возраст\w*|strictly\s+increasing)\b", re.IGNORECASE)
TWO_ARRAYS = re.compile(
    r"\b(?:два\s+(?:\w+\s+){0,2}массива|массивы\s+\w+\s+и\s+\w+"
    r"|two\s+(?:\w+\s+){0,2}arrays|arrays\s+\w+\s+and\s+\w+)\b",
    re.IGNORECASE,
)
DISTINCT_VALUES = re.compile(
    r"\b(?:distinct\s+(?:array\s+)?(?:elements|values)"
    r"|(?:elements|values)\s+(?:are\s+)?(?:pairwise\s+)?distinct"
    r"|элементы\s+(?:\w+\s+){0,3}попарно\s+различн\w*)\b",
    re.IGNORECASE,
)
PARITY = {
    1: re.compile(
        r"\b(?:exactly|ровно)\b[^.!?]{0,48}\b(?:odd|неч[её]тн\w*)\b", re.IGNORECASE
    ),
    0: re.compile(
        r"\b(?:exactly|ровно)\b[^.!?]{0,48}\b(?:even|ч[её]тн\w*)\b", re.IGNORECASE
    ),
}
ITEM_CAP = 192


def _interval(field):
    low, high = field["min"], field["max"]
    if (
        field.get("type", "int") == "int"
        and type(low) is int
        and type(high) is int
        and -(10**35) < low <= high < 10**35
    ):
        return low, high
    return None


def _layout(grammar, statement):
    if (
        grammar is None
        or grammar.spec["kind"] != "rows"
        or not all(
            p.search(statement) for p in (COUNT_WAYS, MODULO, STRICT, TWO_ARRAYS)
        )
        or DISTINCT_VALUES.search(statement)
    ):
        return None
    sections = grammar.spec["sections"]
    if len(sections) != 3 or any(section.get("repeat", 1) != 1 for section in sections):
        return None
    head, first, second = (section["fields"] for section in sections)
    if len(head) not in {2, 3} or len(first) != 1 or len(second) != 1:
        return None
    headers = {}
    for field in head:
        if field.get("count", 1) == 1 and (bounds := _interval(field)):
            headers["$" + field["name"]] = bounds
    if len(headers) != len(head):
        return None
    sizes = []
    intervals = []
    for field in (first[0], second[0]):
        count = field.get("count")
        if not isinstance(count, str) or count not in headers or count in sizes:
            return None
        if not (bounds := _interval(field)) or not 1 <= headers[count][0] <= ITEM_CAP:
            return None
        sizes.append(count)
        intervals.append(bounds)
    shared = max(i[0] for i in intervals), min(i[1] for i in intervals)
    if shared[0] > shared[1]:
        return None
    quota = next((name for name in headers if name not in sizes), None)
    parity = None
    if quota is not None:
        recognized = [p for p, pattern in PARITY.items() if pattern.search(statement)]
        if headers[quota][0] < 0 or len(recognized) != 1:
            return None
        parity = recognized[0]
    return headers, sizes, shared, quota, parity


def multiplicity_applies(grammar, statement) -> bool:
    return _layout(grammar, statement) is not None


def _values(low, high, count, step, required_parity, shift):
    if step == 2:
        low += (required_parity - low) % 2
        high -= (high - required_parity) % 2
    count = min(count, 1 + (high - low) // step)
    if count <= 0:
        return []
    start = shift - (count // 2) * step
    if step == 2:
        start += (required_parity - start) % 2
    start = min(max(start, low), high - (count - 1) * step)
    return list(range(start, start + count * step, step))


def _repeat(values, size, weights):
    units = [weights[i % len(weights)] for i in range(len(values))]
    extra = size - len(values)
    total = sum(units)
    counts = [1 + extra * weight // total for weight in units]
    for i in range(size - sum(counts)):
        counts[i] += 1
    return " ".join(
        str(value)
        for value, count in zip(values, counts, strict=True)
        for _ in range(count)
    )


def multiplicity_cases(grammar, statement, *, max_bytes):
    """Yield small, valid inputs with many different choices of matching indices."""
    layout = _layout(grammar, statement)
    if layout is None or max_bytes <= 0:
        return
    headers, sizes, (low, high), quota, parity = layout
    capacity = min(ITEM_CAP, *(headers[name][1] for name in sizes))
    floor, ceiling = headers[quota] if quota is not None else (0, 0)
    if floor > capacity:
        return
    seen = set()
    profiles = (
        ("multiplicity_balanced", 12, (8,), (8,), 1, 0, 0),
        ("multiplicity_asymmetric", 14, (6, 4, 8), (3, 7, 5), 1, 1, 4),
        ("multiplicity_single_parity", 13, (7,), (5, 8), 2, 0, -3),
        ("multiplicity_compact", 5, (3,), (3,), 1, 0, -1),
    )
    for label, count, left, right, step, skip_parity, shift in profiles:
        count = min(capacity, max(count, 2 * floor if step == 1 else floor))
        requested_parity = (parity if floor else 1 - parity) if quota else 0
        values = _values(low, high, count, step, requested_parity, shift)
        if not values:
            continue
        selected = {}
        if quota is not None:
            available = sum(value % 2 == parity for value in values)
            if available < floor:
                continue
            selected[quota] = min(ceiling, max(floor, available - skip_parity))
        rows = []
        for name, weights in zip(sizes, (left, right), strict=True):
            minimum, maximum = headers[name]
            size = min(maximum, ITEM_CAP, max(minimum, len(values) * max(weights)))
            selected[name] = size
            rows.append(_repeat(values, size, weights))
        header = " ".join(str(selected[name]) for name in headers)
        data = ("\n".join([header, *rows]) + "\n").encode()
        if (
            data not in seen
            and len(data) <= max_bytes
            and grammar.valid(data, expanded=True)
        ):
            seen.add(data)
            yield label, data
