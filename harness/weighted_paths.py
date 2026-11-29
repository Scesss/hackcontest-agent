"""Small alternative routes for typed directed weighted graphs."""

import re

from .inputs import EXPANDED_INPUT_BYTES

DIRECTED = re.compile(r"\b(?:directed|ориентированн\w*|направленн\w*)\b", re.IGNORECASE)
SHORTEST = re.compile(
    r"\b(?:cheapest|shortest|minimum|кратчайш\w*|наименьш\w*|минимальн\w*)\b",
    re.IGNORECASE,
)
PARALLEL = re.compile(r"\b(?:parallel edges|кратн\w* р[её]бр\w*)\b", re.IGNORECASE)
CONNECTED = re.compile(
    r"\b(?:connected graph|graph is connected|связн\w* граф\w*)\b", re.IGNORECASE
)


def weighted_paths_apply(grammar, statement):
    if not (
        grammar
        and grammar.spec["kind"] == "rows"
        and DIRECTED.search(statement)
        and SHORTEST.search(statement)
    ):
        return False
    if re.search(
        r"strongly connected|сильно связн|сильносвяз", statement, re.IGNORECASE
    ):
        return False
    rows = grammar.spec["sections"]
    if len(rows) != 3 or rows[0].get("repeat", 1) != 1:
        return False
    header, edges, queries = rows
    if [len(row["fields"]) for row in rows] != [3, 3, 2]:
        return False
    n, m, q = (field["name"] for field in header["fields"])
    u, v, weight = edges["fields"]
    vertex_fields = (u, v, *queries["fields"])
    return (
        edges.get("repeat") == "$" + m
        and queries.get("repeat") == "$" + q
        and weight["name"] in {"weight", "toll", "cost", "w", "distance", "length"}
        and all(
            field.get("type", "int") == "int" and field.get("count", 1) == 1
            for row in rows
            for field in row["fields"]
        )
        and all(
            field["min"] == 1 and field["max"] == "$" + n for field in vertex_fields
        )
    )


def weighted_path_cases(grammar, statement, *, max_bytes=EXPANDED_INPUT_BYTES):
    if not weighted_paths_apply(grammar, statement):
        return
    shapes = [
        (
            "weighted_route_equal_cost",
            5,
            [(1, 2, 1), (2, 3, 1), (3, 5, 2), (1, 4, 3), (4, 5, 1)],
            [(1, 5)],
        ),
        ("weighted_route_zero_edge", 3, [(1, 2, 0), (2, 3, 2), (1, 3, 7)], [(1, 3)]),
        (
            "weighted_route_changes_source",
            3,
            [(1, 3, 4), (2, 3, 2)],
            [(1, 3), (2, 3), (1, 3)],
        ),
        ("weighted_route_reverse", 3, [(1, 2, 1), (3, 2, 1)], [(1, 3)]),
        ("weighted_route_unreachable", 2, [], [(1, 2), (2, 1)]),
    ]
    if PARALLEL.search(statement) and not re.search(
        r"no parallel|parallel edges.{0,16}(?:forbidden|not allowed)|без кратных|кратные р[её]бра запрещ",
        statement,
        re.IGNORECASE,
    ):
        shapes.insert(
            1, ("weighted_route_parallel", 2, [(1, 2, 8), (1, 2, 3)], [(1, 2)])
        )
        shapes.append(
            ("weighted_route_parallel_reversed", 2, [(1, 2, 3), (1, 2, 8)], [(1, 2)])
        )
    for name, n, edges, queries in shapes:
        if CONNECTED.search(statement) and not edges:
            continue
        lines = [(n, len(edges), len(queries)), *edges, *queries]
        data = "".join(" ".join(map(str, line)) + "\n" for line in lines).encode()
        if len(data) <= max_bytes and grammar.valid(data, expanded=True):
            yield name, data
