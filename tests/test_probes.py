import pytest

from harness.inputs import INPUT_BYTES, Grammar
from harness.probes import deterministic_cases, tool_cases


def test_maximum_keeps_the_maximum_size_and_respects_input_budget():
    grammar = Grammar({"kind": "array", "size": [1, 20_000], "value": [0, 999]})
    data = b"20000\n" + b"999 " * 19_999 + b"999\n"
    assert len(data) > INPUT_BYTES
    assert list(tool_cases(grammar, "boundary_maximum")) == [("maximum", data)]
    assert not list(tool_cases(grammar, "boundary_maximum", max_bytes=INPUT_BYTES))


def test_small_array_cases_include_size_minimum_and_equal_values():
    grammar = Grammar({"kind": "array", "size": [0, 10], "value": [-3, 9]})
    assert list(deterministic_cases(grammar, limit=3)) == [
        ("array_minimum_size", b"0\n\n"),
        ("array_ties", b"4\n9 9 9 9\n"),
        ("maximum", b"10\n9 9 9 9 9 9 9 9 9 9\n"),
    ]
    assert not list(deterministic_cases(grammar, limit=0))


def test_small_cases_respect_distinctness_sortedness_and_global_size():
    grammar = Grammar(
        {
            "kind": "array",
            "size": [2, 12],
            "value": [1, 7],
            "cases": [2, 5],
            "total_size": 6,
            "distinct": True,
            "sorted": True,
        }
    )
    cases = list(deterministic_cases(grammar))
    assert cases
    assert len({data for _, data in cases}) == len(cases)
    assert all(grammar.valid(data, expanded=True) for _, data in cases)
    assert "array_ties" not in dict(cases)


def test_tiny_case_batch_checks_multiple_arrays_in_one_input():
    grammar = Grammar(
        {
            "kind": "array",
            "size": [2, 4],
            "value": [0, 2],
            "cases": [1, 9],
            "total_size": 18,
        }
    )
    cases = dict(tool_cases(grammar, "small_edge_cases"))
    assert cases["array_tiny_batch"].splitlines()[1::2] == [b"2"] * 9
    assert cases["array_tiny_batch"].splitlines()[2::2] == [
        f"{a} {b}".encode() for a in range(3) for b in range(3)
    ]
    assert (
        len(
            dict(tool_cases(grammar, "small_edge_cases", max_bytes=18))[
                "array_tiny_batch"
            ]
        )
        <= 18
    )


@pytest.mark.parametrize(
    "spec",
    [
        {"kind": "array", "size": [2, 10], "value": [3, 3], "distinct": True},
        {
            "kind": "array",
            "size": [2, 10],
            "value": [0, 9],
            "cases": [10, 20],
            "total_size": 3,
        },
        {"kind": "array", "size": [1, 10], "value": [0, 9], "cases": [1000, 2000]},
        {"kind": "graph", "size": [2, 4], "edges": [0, 0], "connected": True},
    ],
)
def test_infeasible_compact_inputs_yield_no_cases(spec):
    assert list(tool_cases(Grammar(spec), "small_edge_cases")) == []


def test_words_and_graphs_use_different_structural_cases():
    word = Grammar({"kind": "word", "size": [1, 10], "alphabet": "ab"})
    cases = dict(tool_cases(word, "small_edge_cases"))
    assert cases["word_alternating"] == b"ababa\n"
    assert cases["word_changed_tail"] == b"aaaab\n"

    graph = Grammar(
        {"kind": "graph", "size": [1, 5], "edges": [0, 9], "connected": True}
    )
    cases = dict(tool_cases(graph, "small_edge_cases"))
    assert cases["graph_path"] == b"4 3\n1 2\n2 3\n3 4\n"
    assert cases["graph_star"] == b"4 3\n1 2\n1 3\n1 4\n"
    assert all(graph.valid(data) for data in cases.values())


def test_small_rows_materialize_counts_and_bound_references():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "n", "min": 2, "max": 20}]},
                {
                    "repeat": "$n",
                    "fields": [
                        {"name": "u", "min": 1, "max": "$n"},
                        {"name": "v", "min": 1, "max": "$n"},
                    ],
                },
            ],
        }
    )
    cases = dict(tool_cases(grammar, "small_edge_cases"))
    assert cases["rows_mixed"] == b"2\n1 2\n2 1\n"
    assert cases["rows_more_rows"] == b"4\n1 4\n4 1\n1 4\n4 1\n"


def test_unknown_deterministic_tool_is_rejected():
    grammar = Grammar({"kind": "integer", "value": [1, 2]})
    with pytest.raises(ValueError, match="Unknown deterministic tool"):
        list(tool_cases(grammar, "invalid"))


def test_maximal_words_keep_word_and_global_length_limits():
    grammar = Grammar(
        {
            "kind": "word",
            "size": [2, 70_000],
            "alphabet": "ab",
            "cases": [2, 3],
            "total_size": 71_000,
        }
    )
    ((strategy, data),) = list(tool_cases(grammar, "boundary_maximum"))
    assert strategy == "maximum"
    assert data.split() == [b"2", b"b" * 70_000, b"bb"]
    assert grammar.valid(data, expanded=True) and not grammar.valid(data)
    assert not list(tool_cases(grammar, "boundary_maximum", max_bytes=70_000))


def test_graph_maximum_respects_expanded_bounds_and_connectedness():
    grammar = Grammar(
        {
            "kind": "graph",
            "size": [2, 2_000],
            "edges": [0, 2_001],
            "connected": True,
        }
    )
    ((strategy, data),) = list(tool_cases(grammar, "boundary_maximum"))
    assert strategy == "maximum"
    head, *edges = data.splitlines()
    assert head == b"2000 2001" and len(edges) == 2001
    assert edges[:3] == [b"1 2", b"2 3", b"3 4"]
    assert grammar.valid(data, expanded=True) and not grammar.valid(data)
    assert not grammar.valid(data.replace(b"1999 2000", b"1 1999"), expanded=True)
    assert not grammar.valid(data.replace(b"1999 2000", b"1 2"), expanded=True)


def test_numeric_tool_hits_signed_integer_and_square_neighbors():
    signed = Grammar({"kind": "integer", "value": [-(2**31) - 2, 2**31 + 2]})
    points = {int(data) for _, data in tool_cases(signed, "numeric_boundaries")}
    assert {0, -1, 1, 2**31 - 1, 2**31, 2**31 + 1, -(2**31) - 1} <= points

    squares = Grammar({"kind": "integer", "value": [70, 90], "cases": [1, 10]})
    points = {
        x
        for _, data in tool_cases(squares, "numeric_boundaries")
        for x in map(int, data.splitlines()[1:])
    }
    assert {80, 81, 82} <= points


def test_sample_neighbors_preserve_rows_and_validate_mutations():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "n", "min": 2, "max": 10}]},
                {
                    "repeat": "$n",
                    "fields": [
                        {"name": "u", "min": 1, "max": "$n"},
                        {"name": "v", "min": 1, "max": "$n"},
                    ],
                },
            ],
        }
    )
    samples = (b"2\n1 2\n2 1\n",)
    cases = list(tool_cases(grammar, "sample_neighbors", samples=samples))
    assert ("sample_swap_rows", b"2\n2 1\n1 2\n") in cases
    assert all(grammar.valid(data) and data not in samples for _, data in cases)
    assert all(len(data) <= 16 for _, data in cases)
    assert len(list(tool_cases(None, "sample_neighbors", samples=samples))) >= len(
        cases
    )
    assert list(tool_cases(None, "numeric_boundaries", samples=samples)) == []


def test_structure_tool_keeps_only_allowed_graph_shapes():
    spec = {"kind": "graph", "size": [1, 6], "edges": [0, 10]}
    variants = dict(tool_cases(Grammar(spec), "structural_shapes"))
    assert {
        "graph_cycle",
        "graph_two_components",
        "graph_isolated_vertex",
    } <= variants.keys()
    connected = dict(
        tool_cases(Grammar({**spec, "connected": True}), "structural_shapes")
    )
    assert "graph_cycle" in connected
    assert (
        "graph_two_components" not in connected
        and "graph_isolated_vertex" not in connected
    )
