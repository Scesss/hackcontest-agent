from harness.inputs import Grammar
from harness.operation_probes import structured_cases


def field(name, minimum, maximum, **options):
    return {"name": name, "min": minimum, "max": maximum, **options}


def rows(*sections):
    return Grammar({"kind": "rows", "sections": list(sections)})


def graph(*, terminals=True):
    sections = [
        {"fields": [field("n", 1, 100), field("m", 0, 300)]},
        {
            "repeat": "$m",
            "fields": [field("u", 1, "$n"), field("v", 1, "$n")],
        },
    ]
    if terminals:
        sections.append({"fields": [field("s", 1, "$n"), field("t", 1, "$n")]})
    return rows(*sections)


def test_graph_probes_respect_permitted_structures():
    grammar = graph()
    restricted = dict(
        structured_cases(grammar, "Given a connected graph and two vertices.")
    )
    assert {"graph_unequal_paths", "graph_path"} <= restricted.keys()
    assert {"graph_parallel_edges", "graph_self_loop", "graph_isolated"}.isdisjoint(
        restricted
    )
    permitted = dict(
        structured_cases(
            grammar,
            "Directed graph. Parallel edges and self-loops are permitted. "
            "The distance from a vertex to itself is zero.",
        )
    )
    assert permitted["graph_parallel_edges"]
    assert permitted["graph_self_loop"].splitlines()[1] == b"1 1"
    assert "graph_cycle_and_isolate" in permitted
    assert all(grammar.valid(data) for data in permitted.values())


def test_range_add_probes_include_queries_after_updates_and_overlap():
    grammar = rows(
        {"fields": [field("n", 1, 12), field("q", 1, 10)]},
        {"fields": [field("value", -9, 9, count="$n")]},
        {
            "repeat": "$q",
            "fields": [
                field("kind", 1, 2),
                field("l", 1, "$n"),
                field("r", 1, "$n"),
                field("delta", -9, 9),
            ],
        },
    )
    statement = (
        "Operation 1 adds the amount to every element. Operation 2 reads the sum."
    )
    probes = dict(structured_cases(grammar, statement))
    overlapping = probes["range_overlapping_updates"].splitlines()[2:]
    assert [line.split()[:1] for line in overlapping] == [[b"1"], [b"1"], [b"2"]]
    assert "range_reversed_endpoints" not in probes
    statement += " The endpoints can be in either order."
    assert "range_reversed_endpoints" in dict(structured_cases(grammar, statement))
    assert not list(structured_cases(grammar, "Operations are provided."))
    assert not list(structured_cases(grammar, statement, max_bytes=2))


def test_tree_probes_preserve_parent_order_and_uneven_depth():
    grammar = rows(
        {"fields": [field("n", 1, 12), field("q", 1, 10)]},
        {"fields": [field("parent", 0, "$n", count="$n")]},
        {"repeat": "$q", "fields": [field("u", 1, "$n"), field("v", 1, "$n")]},
    )
    statement = "Find the lowest common ancestor. The root's parent is encoded as 0."
    probes = dict(structured_cases(grammar, statement))
    n, q = map(int, probes["tree_chain"].splitlines()[0].split())
    assert probes["tree_chain"].splitlines()[1] == b"0 1 2 3 4"
    assert probes["tree_chain"].splitlines()[2:4] == [
        f"2 {n}".encode(),
        f"{n} 2".encode(),
    ]
    assert q == 3
    assert any(
        u == v
        for _, data in structured_cases(grammar, statement + " Vertices may be equal.")
        for u, v in (line.split() for line in data.splitlines()[2:])
    )
    assert all(grammar.valid(data) for data in probes.values())


def test_rollback_graph_probes_require_explicit_commands():
    grammar = rows(
        {"fields": [field("n", 1, 100), field("q", 1, 30)]},
        {
            "repeat": "$q",
            "fields": [field("kind", 1, 4), field("u", 1, "$n"), field("v", 1, "$n")],
        },
    )
    statement = (
        "Type 1 joins the components. If vertices are already connected, the join has no effect. "
        "Type 2 undoes the latest join. If there is none, do nothing. "
        "Type 3 asks for component size. Type 4 asks if both belong to the same component."
    )
    cases = dict(structured_cases(grammar, statement))
    assert all(grammar.valid(data) for data in cases.values())
    assert b"1 1 2\n1 2 1\n" in cases["rollback_redundant_join"]
    assert b"1 3 4\n1 1 3\n3 4 1\n" in cases["rollback_nested_joins"]
    assert not list(structured_cases(grammar, statement.replace("Type 3", "Type 5")))
