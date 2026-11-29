from harness.inputs import Grammar
from harness.probes import deterministic_cases, tool_applies, tool_cases


def test_typed_weighted_route_probes_prioritize_legal_ties_and_parallel_edges():
    def field(name, lo, hi):
        return {"name": name, "min": lo, "max": hi}

    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [field("n", 1, 100), field("m", 0, 200), field("q", 1, 30)]},
                {
                    "repeat": "$m",
                    "fields": [
                        field("u", 1, "$n"),
                        field("v", 1, "$n"),
                        field("weight", 0, 100),
                    ],
                },
                {"repeat": "$q", "fields": [field("a", 1, "$n"), field("b", 1, "$n")]},
            ],
        }
    )
    statement = (
        "Find a minimum-cost route in a directed graph. Parallel edges are allowed."
    )
    assert tool_applies("weighted_paths", grammar, statement)
    probes = dict(deterministic_cases(grammar, statement=statement, limit=5))
    assert next(iter(probes)) == "weighted_route_equal_cost"
    assert "weighted_route_parallel" in probes
    assert all(grammar.valid(data) for data in probes.values())
    no_parallel = statement.replace("are allowed", "are not allowed")
    assert not any(
        "parallel" in name
        for name, _ in tool_cases(grammar, "weighted_paths", statement=no_parallel)
    )
    assert not tool_applies(
        "weighted_paths", grammar, statement.replace("directed", "undirected")
    )
