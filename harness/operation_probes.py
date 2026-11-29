"""Generate small semantic probes for recognizable row-oriented task formats."""

import re

from .inputs import EXPANDED_INPUT_BYTES

GRAPH = re.compile(
    r"\b(?:graphs?|vertices|vertex|edges?|roads?|prerequisites?|граф\w*|"
    r"вершин\w*|р[её]бр\w*|дорог\w*)\b",
    re.IGNORECASE,
)
DIRECTED = re.compile(
    r"\b(?:directed|prerequisites?|ориентированн\w*)\b", re.IGNORECASE
)
CONNECTED = re.compile(
    r"\b(?:connected (?:undirected |directed )?graphs?|(?:graph|network) is connected|"
    r"связн\w* граф\w*|граф\w* связ\w*)\b",
    re.IGNORECASE,
)
PARALLEL = re.compile(
    r"\b(?:(?:parallel|multiple) (?:edges|roads) (?:and self-loops )?"
    r"(?:are |may be )?(?:allowed|permitted)|parallel roads[^.\n]{0,80}(?:allowed|permitted)|"
    r"(?:declarations?|edges?) can be repeated|"
    r"может содержать кратные р[её]бра|кратные р[её]бра допускаются)\b",
    re.IGNORECASE,
)
LOOPS = re.compile(
    r"\b(?:self[- ]loops? (?:are |may be )?(?:allowed|permitted)|"
    r"roads? from a settlement to itself are allowed|course may list itself|"
    r"петли допускаются|допускаются петли)\b",
    re.IGNORECASE,
)
SAME_ENDPOINT = re.compile(
    r"\b(?:distance from a vertex to itself|may be equal|"
    r"расстояни\w* от вершин\w* до себ\w*|могут совпадать)\b",
    re.IGNORECASE,
)
ADD = re.compile(
    r"\b(?:operation|type|command|операци\w*|тип\w*|команд\w*)\s*1\s*[-–—:]?\s*"
    r"(?:adds?|increases?|прибав\w*|добав\w*)\b",
    re.IGNORECASE,
)
QUERY = re.compile(
    r"\b(?:operation|type|command|операци\w*|тип\w*|команд\w*)\s*2\s*[-–—:]?\s*"
    r"(?:reads?|prints?|returns?|outputs?|вывод\w*|чита\w*|найти)\b",
    re.IGNORECASE,
)
UNORDERED = re.compile(
    r"\b(?:endpoints can be in either order|endpoints may be in either order|"
    r"концы (?:могут быть|могут идти) в любом порядке)\b",
    re.IGNORECASE,
)
TREE = re.compile(
    r"\b(?:lowest common ancestor|deepest common ancestor|"
    r"наименьш\w* общ\w* пред\w*|lca)\b",
    re.IGNORECASE,
)
ZERO_ROOT = re.compile(
    r"\b(?:root[^.\n]{0,80}parent[^.\n]{0,40}\b0|"
    r"parent[^.\n]{0,50}root[^.\n]{0,40}\b0|"
    r"родител\w* корн\w*[^.\n]{0,40}\b0)\b",
    re.IGNORECASE,
)


def _is_scalar(field):
    return field.get("type", "int") == "int" and field.get("count", 1) == 1


def _is_vertex(field, vertex_limit):
    return _is_scalar(field) and field["min"] == 1 and field["max"] == vertex_limit


def _header(sections):
    if not sections or sections[0].get("repeat", 1) != 1:
        return None
    fields = sections[0]["fields"]
    if len(fields) == 2 and all(
        _is_scalar(field) and type(field["min"]) is int and type(field["max"]) is int
        for field in fields
    ):
        return fields
    return None


def _encode(lines):
    return "".join(" ".join(map(str, line)) + "\n" for line in lines).encode("ascii")


def _connected(size, edges):
    seen = {1}
    for _ in range(size):
        for u, v in edges:
            if u in seen or v in seen:
                seen.update((u, v))
    return len(seen) == size


def _graph_layout(sections, statement):
    if len(sections) not in {2, 3} or not GRAPH.search(statement):
        return False
    header = _header(sections)
    if not header:
        return False
    vertex_count, edge_count = (field["name"] for field in header)
    edges = sections[1]
    if (
        edges.get("repeat") != "$" + edge_count
        or len(edges["fields"]) != 2
        or not all(_is_vertex(field, "$" + vertex_count) for field in edges["fields"])
    ):
        return False
    if len(sections) == 3:
        terminals = sections[2]
        return (
            terminals.get("repeat", 1) == 1
            and len(terminals["fields"]) == 2
            and all(
                _is_vertex(field, "$" + vertex_count) for field in terminals["fields"]
            )
        )
    return True


def _graph_cases(sections, statement):
    has_terminals = len(sections) == 3
    directed = bool(DIRECTED.search(statement))
    connected = bool(CONNECTED.search(statement))
    parallel = bool(PARALLEL.search(statement))
    loops = bool(LOOPS.search(statement))
    same_endpoint = bool(SAME_ENDPOINT.search(statement))
    shapes = [
        ("reverse_edge", 2, ((2, 1),), (1, 2)),
        ("reverse_query", 2, ((2, 1),), (2, 1)),
        ("unequal_paths", 5, ((1, 2), (1, 3), (2, 5), (3, 4), (4, 5)), (1, 5)),
        ("isolated", 2, (), (1, 2)),
        ("two_groups_joined", 4, ((1, 2), (3, 4), (1, 3)), (2, 4)),
        ("link_through_member", 3, ((1, 2), (3, 2)), (1, 3)),
        ("triangle", 3, ((1, 2), (2, 3), (3, 1)), (1, 3)),
        ("path", 6, tuple((i, i + 1) for i in range(1, 6)), (1, 6)),
    ]
    if directed:
        shapes.extend(
            (
                ("two_cycle", 2, ((1, 2), (2, 1)), (1, 2)),
                ("cycle_and_isolate", 3, ((1, 2), (2, 1)), (1, 3)),
            )
        )
    if parallel:
        shapes.append(("parallel_edges", 2, ((1, 2), (1, 2)), (1, 2)))
    if loops:
        shapes.append(("self_loop", 1, ((1, 1),), (1, 1)))
    if same_endpoint:
        shapes.append(("same_endpoint", 1, (), (1, 1)))

    for name, size, edges, terminals in shapes:
        if connected and not _connected(size, edges):
            continue
        if has_terminals and terminals[0] == terminals[1] and not same_endpoint:
            continue
        lines = [(size, len(edges)), *edges]
        if has_terminals:
            lines.append(terminals)
        yield f"graph_{name}", _encode(lines)


def _query_layout(sections):
    if len(sections) != 3:
        return None
    header = _header(sections)
    if not header:
        return None
    size, queries = header
    data, operations = sections[1:]
    if (
        data.get("repeat", 1) != 1
        or len(data["fields"]) != 1
        or data["fields"][0].get("type", "int") != "int"
        or data["fields"][0].get("count") != "$" + size["name"]
        or operations.get("repeat") != "$" + queries["name"]
    ):
        return None
    return size, queries, data["fields"][0], operations["fields"]


def _range_cases(layout, statement):
    size, queries, values, fields = layout
    if len(fields) != 4 or not ADD.search(statement) or not QUERY.search(statement):
        return
    kind, lower, upper, delta = fields
    if not (
        _is_scalar(kind)
        and (kind["min"], kind["max"]) == (1, 2)
        and all(_is_vertex(field, "$" + size["name"]) for field in (lower, upper))
        and _is_scalar(delta)
        and all(
            type(field[key]) is int
            for field in (values, delta)
            for key in ("min", "max")
        )
    ):
        return
    n = max(3, size["min"])
    if not 3 <= n <= min(size["max"], 64):
        return
    initial = [min(values["max"], max(values["min"], i + 1)) for i in range(n)]
    low, high = delta["min"], delta["max"]
    positive = min(high, max(low, 1))
    negative = max(low, min(high, -1))
    dummy = min(high, max(low, 0))
    patterns = [
        (
            "range_update_then_subquery",
            [(1, 1, n, positive), (2, 2, n, dummy)],
        ),
        (
            "range_overlapping_updates",
            [(1, 1, n, positive), (1, 2, n, negative), (2, 1, n, dummy)],
        ),
        (
            "range_point_update",
            [(2, 2, n, dummy), (1, n, n, negative), (2, n, n, dummy)],
        ),
    ]
    if UNORDERED.search(statement):
        patterns.insert(1, ("range_reversed_endpoints", [(2, n, 1, dummy)]))
    for name, operations in patterns:
        if len(operations) > queries["max"] or queries["min"] > 16:
            continue
        operations += [(2, 1, n, dummy)] * max(0, queries["min"] - len(operations))
        yield name, _encode([(n, len(operations)), initial, *operations])


def _tree_cases(layout, statement):
    size, queries, parent, fields = layout
    if not (
        len(fields) == 2
        and all(_is_vertex(field, "$" + size["name"]) for field in fields)
        and parent["min"] == 0
        and parent["max"] == "$" + size["name"]
        and TREE.search(statement)
        and ZERO_ROOT.search(statement)
    ):
        return
    n = max(5, size["min"])
    if n > min(64, size["max"]) or queries["min"] > 16:
        return
    patterns = [
        ("tree_chain", [0, *range(1, n)], [(2, n), (n, 2), (n, n), (1, n)]),
        (
            "tree_split_branches",
            [0, 1, 1, *(2 + vertex % 2 for vertex in range(4, n + 1))],
            [(4, 5), (3, 5), (2, 5), (5, 3), (1, 1)],
        ),
        ("tree_star", [0, *([1] * (n - 1))], [(2, n), (n, 2), (n, n), (1, n)]),
    ]
    same_endpoint = bool(SAME_ENDPOINT.search(statement))
    for name, parents, cases in patterns:
        if not same_endpoint:
            cases = [(a, b) for a, b in cases if a != b]
        # Separate short cases still work when each input has a single query.
        width = max(1, min(queries["max"], len(cases)))
        for start in range(0, len(cases), width):
            chunk = cases[start : start + width]
            chunk.extend([(1, n)] * max(0, queries["min"] - len(chunk)))
            yield name, _encode([(n, len(chunk)), parents, *chunk])


_JOIN = re.compile(
    r"\b(?:type|operation|тип|операци\w*)\s*1\s*[-–—:]?\s*(?:joins?|unites?|merges?|объедин\w*)",
    re.IGNORECASE,
)
_UNDO = re.compile(
    r"\b(?:type|operation|тип|операци\w*)\s*2\s*[-–—:]?\s*(?:undo\w*|rolls?\s+back|отмен\w*|откат\w*)",
    re.IGNORECASE,
)
_SIZE = re.compile(
    r"\b(?:type|operation|тип|операци\w*)\s*3\b[^.\n]{0,65}\b(?:size|размер\w*)",
    re.IGNORECASE,
)
_CONNECTIVITY = re.compile(
    r"\b(?:type|operation|тип|операци\w*)\s*4\b[^.\n]{0,85}\b(?:connected|same component|связ\w*|одн\w* компонент\w*)",
    re.IGNORECASE,
)


_REDUNDANT_JOIN = re.compile(
    r"(?:already connected|same component|уже связ\w*|одн\w* компонент\w*)"
    r"[^.\n]{0,60}(?:no effect|no-op|do(?:es)? nothing|не измен\w*|ничего)",
    re.IGNORECASE,
)
_EMPTY_UNDO = re.compile(
    r"(?:if there is none|no (?:previous |pending )?(?:changes?|joins?)|если[^.\n]{0,35}нет)"
    r"[^.\n]{0,35}(?:do nothing|no effect|nothing happens|ничего)",
    re.IGNORECASE,
)


def _undoable_set_cases(sections, statement):
    counts = _header(sections)
    if (
        len(sections) != 2
        or not counts
        or not all(
            pattern.search(statement)
            for pattern in (_JOIN, _UNDO, _SIZE, _CONNECTIVITY)
        )
    ):
        return
    size, queries = counts
    operations = sections[1]
    fields = operations["fields"]
    if (
        operations.get("repeat") != "$" + queries["name"]
        or len(fields) != 3
        or fields[0]["name"] not in {"kind", "type", "op", "command"}
        or not _is_scalar(fields[0])
        or fields[0]["min"] != 1
        or fields[0]["max"] != 4
        or tuple(field["name"] for field in fields[1:]) != ("u", "v")
        or not all(_is_vertex(field, "$" + size["name"]) for field in fields[1:])
    ):
        return
    n = max(4, size["min"])
    if n > min(64, size["max"]) or not 1 <= queries["min"] <= 32:
        return
    patterns = (
        (
            "rollback_redundant_join",
            [
                (1, 1, 2),
                (1, 2, 1),
                (3, 1, 2),
                (2, 1, 2),
                (4, 1, 2),
                (3, 2, 1),
                (1, 2, 1),
                (4, 1, 2),
            ],
        ),
        (
            "rollback_nested_joins",
            [
                (1, 1, 2),
                (1, 3, 4),
                (1, 1, 3),
                (3, 4, 1),
                (4, 2, 4),
                (2, 1, 2),
                (3, 4, 1),
                (4, 2, 4),
                (1, 2, 4),
                (4, 1, 3),
                (2, 1, 2),
                (2, 1, 2),
                (3, 3, 1),
                (4, 3, 4),
                (3, 2, 1),
            ],
        ),
        (
            "rollback_empty_then_rejoin",
            [
                (2, 1, 2),
                (1, 1, 2),
                (2, 2, 1),
                (2, 1, 2),
                (1, 2, 3),
                (3, 3, 1),
                (4, 1, 3),
                (1, 1, 3),
                (3, 2, 1),
            ],
        ),
    )
    for name, commands in patterns:
        if name == "rollback_redundant_join" and not _REDUNDANT_JOIN.search(statement):
            continue
        if name == "rollback_empty_then_rejoin" and not _EMPTY_UNDO.search(statement):
            continue
        commands.extend([(4, 1, 2)] * max(0, queries["min"] - len(commands)))
        if len(commands) <= queries["max"]:
            yield name, _encode([(n, len(commands)), *commands])


def _reroot_cases(sections, statement):
    counts = _header(sections)
    if (
        len(sections) != 4
        or not counts
        or not all(
            re.search(pattern, statement, re.IGNORECASE)
            for pattern in (
                r"first parent is 0[^.\n]{0,100}1\s*\.\.\s*i-1",
                r"initially vertex 1 is the logical root",
                r"\btype\s*1\s+changes\s+the\s+logical\s+root",
                r"\btype\s*2\s+replaces\s+the\s+weight",
                r"\btype\s*3\b[^.\n]{0,75}\bsum\b[^.\n]{0,65}\bsubtree\b",
            )
        )
    ):
        return
    size, queries = counts
    parents, weights, commands = sections[1:]
    vertex_limit = "$" + size["name"]
    if not (
        all(part.get("repeat", 1) == 1 for part in (parents, weights))
        and all(len(part["fields"]) == 1 for part in (parents, weights))
        and commands.get("repeat") == "$" + queries["name"]
        and len(commands["fields"]) == 3
    ):
        return
    parent, weight = parents["fields"][0], weights["fields"][0]
    kind, vertex, value = commands["fields"]
    if not (
        parent.get("count") == weight.get("count") == vertex_limit
        and parent["min"] == 0
        and parent["max"] == vertex_limit
        and kind["min"] == 1
        and kind["max"] == 3
        and _is_scalar(kind)
        and _is_vertex(vertex, vertex_limit)
        and _is_scalar(value)
        and all(
            type(boundary) is int
            for field in (weight, value)
            for boundary in (field["min"], field["max"])
        )
    ):
        return
    n = max(5, size["min"])
    if n > min(64, size["max"]) or not 1 <= queries["min"] <= 32:
        return
    low, high = weight["min"], weight["max"]
    values = [min(high, max(low, i)) for i in range(1, n + 1)]
    replacement = min(value["max"], max(value["min"], -1))
    dummy = min(value["max"], max(value["min"], 0))
    ops = [
        (1, 5, dummy),
        (3, 2, dummy),
        (3, 5, dummy),
        (3, 3, dummy),
        (1, 3, dummy),
        (3, 2, dummy),
        (3, 1, dummy),
        (2, 4, replacement),
        (2, 4, replacement),
        (3, 4, dummy),
        (3, 3, dummy),
    ]
    ops.extend([(3, 3, dummy)] * max(0, queries["min"] - len(ops)))
    if len(ops) <= queries["max"]:
        yield (
            "reroot_cross_subtree_updates",
            _encode([(n, len(ops)), (0, 1, 1, 2, 4, *([1] * (n - 5))), values, *ops]),
        )


def structured_cases(grammar, statement, *, max_bytes=EXPANDED_INPUT_BYTES):
    """Yield distinct probes whose structure is supported by the input description."""
    if grammar.spec.get("kind") != "rows" or max_bytes < 1:
        return
    sections = grammar.spec["sections"]
    statement = statement.replace("`", "").replace("$", "")
    if _graph_layout(sections, statement):
        candidates = _graph_cases(sections, statement)
    elif _UNDO.search(statement):
        candidates = _undoable_set_cases(sections, statement)
    elif len(sections) == 4:
        candidates = _reroot_cases(sections, statement)
    elif layout := _query_layout(sections):
        if TREE.search(statement):
            candidates = _tree_cases(layout, statement)
        else:
            candidates = _range_cases(layout, statement)
    else:
        return

    seen = set()
    for name, data in candidates:
        if (
            len(data) <= max_bytes
            and data not in seen
            and grammar.valid(data, expanded=True)
        ):
            seen.add(data)
            yield name, data
