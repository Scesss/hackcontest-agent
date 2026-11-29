"""Interpreter for small, typed, line-oriented formats. No eval or executable rules."""

import re

NAME = re.compile(r"[a-z][a-z0-9_]{0,30}")


def max_repeated_queries(row_bytes, byte_limit):
    width = row_bytes + 1
    count = max(0, (byte_limit - 2) // width)
    while count and len(str(count)) + 1 + count * width > byte_limit:
        count -= 1
    return count


def bound(value, names):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.startswith("$") and value[1:] in names:
        return names[value[1:]]
    raise ValueError("Expected an integer or a reference to an earlier scalar")


def sections(spec):
    rows = spec.get("sections")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 32:
        raise ValueError("rows requires 1..32 sections")
    for row in rows:
        if not isinstance(row, dict) or row.keys() - {"repeat", "fields"}:
            raise ValueError("Unknown row constraint")
        fields = row.get("fields")
        if not isinstance(fields, list) or not 1 <= len(fields) <= 32:
            raise ValueError("Each section needs fields")
        for f in fields:
            if not isinstance(f, dict) or not NAME.fullmatch(str(f.get("name", ""))):
                raise ValueError("Invalid field")
            typ = f.get("type", "int")
            allowed = {"name", "type", "count", "min", "max"}
            if typ == "word":
                allowed.add("alphabet")
                alphabet = f.get("alphabet")
                if (
                    not isinstance(alphabet, str)
                    or not alphabet
                    or any(c.isspace() for c in alphabet)
                ):
                    raise ValueError("Explicit word alphabet required")
            if (
                typ not in {"int", "word"}
                or f.keys() - allowed
                or not {"min", "max"} <= f.keys()
            ):
                raise ValueError("Unsupported field constraints")
    return rows


def valid_rows(rows, data, *, max_items=512):
    lines = iter(data.decode("utf-8").splitlines())
    names = {}
    try:
        for section in rows:
            times = bound(section.get("repeat", 1), names)
            if not 0 <= times <= max_items:
                return False
            for _ in range(times):
                tokens = iter(next(lines).split())
                for field in section["fields"]:
                    count = bound(field.get("count", 1), names)
                    low, high = bound(field["min"], names), bound(field["max"], names)
                    if not 0 <= count <= max_items:
                        return False
                    for _ in range(count):
                        token = next(tokens)
                        if field.get("type") == "word":
                            if set(token) - set(field["alphabet"]):
                                return False
                            value = len(token)
                        else:
                            if not re.fullmatch(r"-?[0-9]{1,35}", token):
                                return False
                            value = int(token)
                        if not low <= value <= high:
                            return False
                        if count == 1 and field.get("type") != "word":
                            names[field["name"]] = value
                if next(tokens, None) is not None:
                    return False
        return next(lines, None) is None
    except (StopIteration, ValueError, TypeError):
        return False
