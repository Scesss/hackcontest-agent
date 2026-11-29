"""Recombine bounded operation traces from published input examples."""

import re
from itertools import islice, pairwise

OPERATIONS = re.compile(
    r"\b(?:операци\w*|команд\w*|обновлен\w*|откат\w*|запрос\w*|"
    r"operations?|commands?|updates?|quer(?:y|ies)|rollback)\b",
    re.IGNORECASE,
)
OP_COUNT = re.compile(
    r"(?:числ\w*|количеств\w*)\s+(?:операци\w*|запрос\w*|команд\w*)|"
    r"(?:number|count)\s+of\s+(?:operations?|queries|commands?)",
    re.IGNORECASE,
)
ORDER_DEPENDENT = re.compile(
    r"персистент|верси\w*|откат\w*|удален\w*|извлеч\w*|\b(?:persistent|versions?|rollback|delet\w*|pop|remove)\b",
    re.IGNORECASE,
)
READ_CODES = {b"?", b"query", b"get", b"sum", b"min", b"max", b"read"}
COUNT_NAMES = {
    "q",
    "m",
    "queries",
    "operations",
    "operation_count",
    "query_count",
    "commands",
}
MAX_OPERATIONS = 24


def _typed_q(grammar, header):
    if not grammar or grammar.spec["kind"] != "rows":
        return None
    sections = grammar.spec["sections"]
    if len(sections) < 2:
        return None
    first, last = sections[0], sections[-1]
    if first.get("repeat", 1) != 1 or len(first["fields"]) != len(header):
        return None
    for i, field in enumerate(first["fields"]):
        if (
            field["name"] in COUNT_NAMES
            and field.get("type", "int") == "int"
            and field.get("count", 1) == 1
            and last.get("repeat") == "$" + field["name"]
        ):
            return i
    return None


def _sample_layout(grammar, sample, statement):
    lines = [line.split() for line in sample.splitlines()]
    if not 3 <= len(lines) <= 64 or any(not line for line in lines):
        return None
    header = lines[0]
    index = _typed_q(grammar, header)
    if index is None:
        if not OP_COUNT.search(statement) or not all(
            token.isdigit() for token in header
        ):
            return None
        possibilities = [
            i
            for i, token in enumerate(header)
            if len(token) <= 2
            and 2 <= int(token) <= min(MAX_OPERATIONS, len(lines) - 1)
        ]
        if len(possibilities) == 1:
            index = possibilities[0]
        elif (
            len(header) == 2
            and all(len(token) <= 4 for token in header)
            and re.search(r"массив|array", statement, re.IGNORECASE)
            and len(lines[1]) == int(header[0])
            and len(lines) == int(header[1]) + 2
        ):
            index = 1
        else:
            return None
    if index is None or not header[index].isdigit() or len(header[index]) > 2:
        return None
    count = int(header[index])
    if not 2 <= count <= min(MAX_OPERATIONS, len(lines) - 1):
        return None
    ops = lines[-count:]
    if len({line[0] for line in ops}) < 2:
        return None
    return index, lines[:-count], ops


AFFINE = re.compile(
    r"аффинн\w*|\baffine\w*|\ba\s*\*\s*x\s*\+\s*b\b",
    re.IGNORECASE,
)


def _affine_variants(grammar, statement, prefix, q_index):
    if not grammar or grammar.spec["kind"] != "rows" or not AFFINE.search(statement):
        return
    sections = grammar.spec["sections"]
    if len(sections) != 3 or len(prefix) != 2 or len(prefix[0]) != 2:
        return
    fields = sections[2]["fields"]
    aliases = (
        {"t", "type", "op", "opcode"},
        {"l", "left", "lo"},
        {"r", "right", "hi"},
        {"a", "mul", "multiplier", "scale"},
        {"b", "add", "offset", "shift"},
    )
    if len(fields) != len(aliases) or any(
        field["name"] not in allowed
        or field.get("type", "int") != "int"
        or field.get("count", 1) != 1
        for field, allowed in zip(fields, aliases, strict=True)
    ):
        return
    op, left, right, a, b = fields
    size_field = sections[0]["fields"][1 - q_index]["name"]
    if (
        (op["min"], op["max"]) != (0, 1)
        or left["min"] != 1
        or left["max"] != "$" + size_field
        or right["max"] != "$" + size_field
        or not all(
            type(field[key]) is int for field in (a, b) for key in ("min", "max")
        )
        or not all(field["min"] <= 0 <= field["max"] for field in (a, b))
    ):
        return
    n = len(prefix[1])
    if (
        n < 2
        or not prefix[0][1 - q_index].isdigit()
        or int(prefix[0][1 - q_index]) != n
    ):
        return
    middle = n // 2

    def update(l, r, multiplier, offset):
        return [str(v).encode() for v in (0, l, r, multiplier, offset)]

    def query(l, r):
        return [str(v).encode() for v in (1, l, r, 0, 0)]

    mul_a, mul_b = min(2, a["max"]), min(3, a["max"])
    add_a, add_b = min(3, b["max"]), min(5, b["max"])
    first = update(1, n, mul_a, add_a)
    second = update(1, n, mul_b, add_b)
    yield "affine_compose_then_partial", [first, second, query(1, middle), query(n, n)]
    yield (
        "affine_reverse_composition",
        [second, first, query(middle + 1, n), query(1, n)],
    )
    yield (
        "affine_overlapping_updates",
        [first, update(middle, n, mul_b, add_b), query(1, middle), query(middle, n)],
    )
    if a["max"] >= 1:
        yield (
            "affine_reset_then_identity",
            [
                first,
                update(1, n, 0, add_b),
                update(1, n, 1, 0),
                query(n, n),
                query(1, n),
            ],
        )
    yield (
        "affine_singleton_at_split",
        [
            update(middle + 1, middle + 1, mul_b, add_b),
            query(middle + 1, middle + 1),
            query(1, n),
        ],
    )
    yield (
        "affine_reduce_half_totals",
        [
            update(1, middle, 0, b["max"]),
            update(middle + 1, n, 0, b["max"]),
            query(1, n),
        ],
    )
    yield (
        "affine_large_coefficients",
        [update(1, n, a["max"], b["max"]), second, query(middle, n), query(1, 1)],
    )


def _range_minimum_variants(grammar, statement, prefix, q_index):
    if not grammar or grammar.spec["kind"] != "rows" or len(prefix) != 2:
        return
    actions = r"(?:type|тип)\s*{}[^.\n]{{0,55}}\b(?:{})"
    if not all(
        re.search(actions.format(code, verb), statement, re.IGNORECASE)
        for code, verb in (
            (1, r"adds?|прибав\w*"),
            (2, r"assigns?|присваива\w*"),
            (3, r"minimum|минимум"),
        )
    ):
        return
    sections = grammar.spec["sections"]
    if len(sections) != 3 or len(prefix[0]) != 2:
        return
    fields = sections[-1]["fields"]
    if len(fields) != 4 or any(
        field.get("type", "int") != "int" or field.get("count", 1) != 1
        for field in fields
    ):
        return
    op, left, right, value = fields
    size = sections[0]["fields"][1 - q_index]["name"]
    if (
        (op["min"], op["max"]) != (1, 3)
        or not all(
            (field["min"], field["max"]) == (1, "$" + size) for field in (left, right)
        )
        or not all(type(value[key]) is int for key in ("min", "max"))
        or not value["min"] <= 0 <= value["max"]
    ):
        return
    n = len(prefix[1])
    if n < 2:
        return
    m = n // 2
    pos, neg = min(7, value["max"]), max(-5, value["min"])
    whole = (1, n)
    lhalf, rhalf = (1, m), (m + 1, n)
    edge = (m + 1, m + 1)
    traces = [
        (
            "add_then_assign_partial_minimum",
            [(1, *whole, pos), (2, *whole, neg), (3, *lhalf, 0), (3, *whole, 0)],
        ),
        (
            "assign_then_add_partial_minimum",
            [(2, *whole, pos), (1, *whole, neg), (3, *rhalf, 0), (3, *whole, 0)],
        ),
        (
            "zero_assignment_and_overlap",
            [
                (1, *whole, neg),
                (2, *whole, 0),
                (1, *edge, pos),
                (3, *edge, 0),
                (3, *whole, 0),
            ],
        ),
        (
            "inclusive_singleton_minimum",
            [(2, *whole, pos), (2, *edge, neg), (3, *edge, 0), (3, *whole, 0)],
        ),
        (
            "overlapping_ranges_minimum",
            [
                (2, *whole, pos),
                (1, *lhalf, neg),
                (2, *rhalf, 0),
                (1, m, n, neg),
                (3, m, m + 1, 0),
                (3, *whole, 0),
            ],
        ),
    ]
    if re.search(
        r"smaller endpoint to the larger|either order|любом порядке",
        statement,
        re.IGNORECASE,
    ):
        traces.append(
            (
                "reversed_update_minimum",
                [(2, n, 1, pos), (1, n, m + 1, neg), (3, n, m + 1, 0), (3, *whole, 0)],
            )
        )
    for name, trace in traces:
        yield name, [[str(token).encode() for token in row] for row in trace]


def operation_sequence_cases(grammar, samples, statement, *, max_bytes):
    """Preserve the original instance and vary only its operation trace."""
    if not OPERATIONS.search(statement):
        return
    samples = tuple(islice(samples, 3))
    seen = {tuple(sample.split()) for sample in samples}
    for sample in samples:
        if len(sample) > min(16_384, max_bytes):
            continue
        layout = _sample_layout(grammar, sample, statement)
        if not layout:
            continue
        index, prefix, ops = layout
        if ORDER_DEPENDENT.search(statement):
            variants = (
                [("repeated_final_read", [*ops, ops[-1]])]
                if ops[-1][0].lower() in READ_CODES
                else []
            )
        else:
            variants = list(_affine_variants(grammar, statement, prefix, index))
            variants.extend(_range_minimum_variants(grammar, statement, prefix, index))
            for i, (a, b) in enumerate(pairwise(ops)):
                if a[0] == b[0]:
                    continue
                head, tail = ops[:i], ops[i + 2 :]
                variants.extend(
                    (
                        ("adjacent_operation_reversal", [*head, b, a, *tail]),
                        ("repeated_adjacent_operation", [*head, a, a, b, *tail]),
                        ("alternating_operation_block", [*head, a, b, a, b, *tail]),
                    )
                )
                if len(variants) >= 9:
                    break
        for name, trace in variants:
            if len(trace) > MAX_OPERATIONS:
                continue
            header = prefix[0].copy()
            header[index] = str(len(trace)).encode()
            lines = [header, *prefix[1:], *trace]
            data = b"\n".join(b" ".join(line) for line in lines) + b"\n"
            key = tuple(data.split())
            if (
                len(data) <= max_bytes
                and key not in seen
                and (grammar is None or grammar.valid(data, expanded=True))
            ):
                seen.add(key)
                yield name, data
