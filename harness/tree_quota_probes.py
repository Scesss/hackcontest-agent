"""Small weighted trees where an exact quota couples choices across branches."""

import re
from collections import deque

from .inputs import EXPANDED_INPUT_BYTES
from .rows import bound

TREE = re.compile(r"\b(?:tree|дерев(?:[оауыье]|ом|ья\w*))\b", re.IGNORECASE)
EXACT_PAIRS = re.compile(
    r"\b(?:exactly|ровно)\s+[`(]*\w+[`)]*[^.!?\n]{0,32}?\b"
    r"(?:pairs?|пар(?:а|ы|е|у|ой|ами|ам|ах)?)\b"
    r"|\b(?:exact|fixed)\s+(?:number|quota)\s+of\s+pairs\b"
    r"|\bточн\w*\s+(?:числ\w*|количеств\w*)\s+пар\b",
    re.IGNORECASE,
)
ZERO_BASED = re.compile(
    r"zero[- ]based|0[- ]based|нумер\w*[^.\n]{0,40}\b(?:с|от)\s+0\b",
    re.IGNORECASE,
)
NAMES = {"n", "vertices", "vertex_count", "nodes", "node_count", "size"}
QUOTAS = {"k", "p", "pairs", "pair_count", "quota", "required_pairs"}
PARENTS = {"p", "parent", "parents", "pred", "ancestor"}
WEIGHTS = {"a", "w", "weight", "weights", "value", "values", "score", "scores", "cost"}


def _layout(grammar, statement):
    if not (
        grammar
        and grammar.spec["kind"] == "rows"
        and TREE.search(statement)
        and EXACT_PAIRS.search(statement)
    ):
        return None
    sections = grammar.spec["sections"]
    if (
        len(sections) != 3
        or [len(section["fields"]) for section in sections] != [2, 1, 1]
        or any(section.get("repeat", 1) != 1 for section in sections)
        or any(
            field.get("type", "int") != "int"
            for section in sections
            for field in section["fields"]
        )
    ):
        return None
    header = sections[0]["fields"]
    nodes = next((field for field in header if field["name"] in NAMES), None)
    quota = next((field for field in header if field["name"] in QUOTAS), None)
    if (
        not nodes
        or not quota
        or any(field.get("count", 1) != 1 for field in header)
        or any(type(nodes[key]) is not int for key in ("min", "max"))
    ):
        return None
    count = "$" + nodes["name"]
    arrays = [section["fields"][0] for section in sections[1:]]
    parent = next((field for field in arrays if field["name"] in PARENTS), None)
    weight = next((field for field in arrays if field["name"] in WEIGHTS), None)
    if (
        not parent
        or not weight
        or parent["min"] not in (-1, 0)
        or any(field.get("count") != count for field in arrays)
        or any(
            type(field[key]) is not int and field[key] != count
            for field in (quota, weight)
            for key in ("min", "max")
        )
    ):
        return None
    return nodes, quota, parent, weight


def tree_quota_applies(grammar, statement):
    return _layout(grammar, statement) is not None


SHAPES = (
    ("two_deep_branches", (0, 1, 1, 2, 3, 4, 5)),
    ("nested_forks", (0, 1, 1, 2, 2, 3, 4, 5, 6)),
    ("three_competing_children", (0, 1, 1, 1, 2, 3, 4)),
    ("balanced_fork", (0, 1, 1, 2, 2, 3, 3)),
    ("separated_path", (0, 1, 2, 3, 4, 5, 6, 7, 8)),
    ("competing_star", (0, 1, 1, 1, 1, 1)),
    ("single_edge", (0, 1)),
    ("single_vertex", (0,)),
)


def _rooted(parents, root):
    adjacent = [[] for _ in parents]
    for vertex, parent in enumerate(parents[1:], 1):
        adjacent[parent - 1].append(vertex)
        adjacent[vertex].append(parent - 1)
    order, oriented = [], []
    pending = deque([(root, 0)])
    while pending:
        vertex, caller = pending.popleft()
        order.append(vertex)
        oriented.append(caller)
        pending.extend(
            (neighbor, len(order))
            for neighbor in adjacent[vertex]
            if caller == 0 or neighbor != order[caller - 1]
        )
    return oriented, order, [len(v) for v in adjacent]


def _weight_patterns(degree):
    return (
        ("signed", [(7 * i + 3 * d) % 19 - 9 for i, d in enumerate(degree)]),
        ("all_negative", [-(1 + (3 * i + d) % 8) for i, d in enumerate(degree)]),
        (
            "junction_bonus",
            [15 if d >= 3 else 6 - 4 * (i % 3) for i, d in enumerate(degree)],
        ),
        ("ties", [4 if d == 1 or i % 3 == 0 else -2 for i, d in enumerate(degree)]),
    )


def tree_quota_cases(grammar, statement, *, max_bytes=EXPANDED_INPUT_BYTES):
    """Yield grammar-valid cases with legal rooted trees and bounded pair quotas."""
    layout = _layout(grammar, statement)
    if layout is None:
        return
    vertex, quota, parent, weight = layout
    header = grammar.spec["sections"][0]["fields"]
    parents_first = grammar.spec["sections"][1]["fields"][0] is parent
    zero_based = ZERO_BASED.search(statement) is not None
    seen = set()
    for weight_index in range(4):
        for name, parents in SHAPES:
            n = len(parents)
            if not vertex["min"] <= n <= vertex["max"]:
                continue
            names = {vertex["name"]: n}
            k_low = max(0, bound(quota["min"], names))
            k_high = min(n // 2, bound(quota["max"], names))
            w_low, w_high = bound(weight["min"], names), bound(weight["max"], names)
            roots = (0, n - 1) if n >= 5 and weight_index in {0, 2} else (0,)
            for root in roots:
                oriented, order, degrees = _rooted(parents, root)
                oriented[0] = parent["min"]
                if zero_based:
                    oriented[1:] = [p - 1 for p in oriented[1:]]
                pattern, values = _weight_patterns(degrees)[weight_index]
                values = [max(w_low, min(w_high, values[i])) for i in order]
                for k in dict.fromkeys((2, 3, 1, k_high, k_low)):
                    if not k_low <= k <= k_high:
                        continue
                    scalar_values = (n, k) if header[0] is vertex else (k, n)
                    arrays = (oriented, values) if parents_first else (values, oriented)
                    data = "".join(
                        " ".join(map(str, row)) + "\n"
                        for row in (scalar_values, *arrays)
                    ).encode()
                    if (
                        data not in seen
                        and len(data) <= max_bytes
                        and grammar.valid(data, expanded=True)
                    ):
                        seen.add(data)
                        yield f"tree_quota_{name}_{pattern}_root{root}_k{k}", data
