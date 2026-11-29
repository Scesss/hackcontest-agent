"""Build membership probes on a recurrence's actual terms and their neighbors."""

import re
from decimal import Decimal

FIBONACCI = re.compile(r"fibonacci|фибоначчи", re.IGNORECASE)


def fibonacci_cases(grammar, statement, *, max_bytes):
    if not FIBONACCI.search(statement) or grammar.spec["kind"] != "rows":
        return
    sections = grammar.spec["sections"]
    if len(sections) != 2 or any(len(section["fields"]) != 1 for section in sections):
        return
    count, value = (section["fields"][0] for section in sections)
    if (
        not all(
            type(count[key]) is int and type(value[key]) is int
            for key in ("min", "max")
        )
        or sections[1].get("repeat") != "$" + count["name"]
        or value.get("type") != "word"
        or set(value.get("alphabet", "")) != set("0123456789")
    ):
        return
    digits = min(5000, value["max"])
    if not 1 <= value["min"] <= digits or not 1 <= count["min"] <= count["max"]:
        return
    lo, hi = 10 ** (value["min"] - 1), 10**digits
    center = {
        index + offset
        for index in (1, 10, 100, 1000, 10000)
        for offset in (-1, 0, 1, 2, 4)
    }
    current = following = 1
    terms = []
    previous = None
    index = 1
    while current < hi:
        if current >= lo and index in center:
            terms.append(current)
        previous, current, following = current, following, current + following
        index += 1

    def make(values):
        rows = []
        size = 0
        min_count = count["min"]
        for item in dict.fromkeys(v for v in values if lo <= v < hi):
            if len(rows) == count["max"]:
                break
            encoded = str(Decimal(item)).encode() + b"\n"
            if size + len(encoded) + len(str(len(rows) + 1)) + 1 > max_bytes:
                continue
            rows.append(encoded)
            size += len(encoded)
        if len(rows) >= min_count:
            return f"{len(rows)}\n".encode() + b"".join(rows)
        return None

    if ordinary := make(item for term in terms for item in (term, term - 1, term + 1)):
        yield "fibonacci_index_neighbors", ordinary
    if previous is not None:
        tail = make((previous, previous - 1, previous + 1, hi - 1))
        if tail and tail != ordinary:
            yield "fibonacci_digit_limit", tail
