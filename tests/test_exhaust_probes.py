from harness.exhaust_probes import exhaustive_cases
from harness.inputs import Grammar


def test_word_probes_include_a_repeated_block_with_an_internal_border():
    grammar = Grammar({"kind": "word", "size": [1, 20], "alphabet": "xy"})
    cases = list(exhaustive_cases(grammar, "Read a word."))
    assert all(grammar.valid(data) for _, data in cases)
    blocks = [
        data.strip()[: len(data.strip()) // 2]
        for name, data in cases
        if name == "word_bordered_repetition"
        and data.strip()[: len(data.strip()) // 2]
        == data.strip()[len(data.strip()) // 2 :]
    ]
    assert any(block[0] == block[-1] and len(set(block)) > 1 for block in blocks)
    assert any(
        name == "word_single_change" and len(set(data.strip())) > 1
        for name, data in cases
    )


def test_curated_integer_probes_cover_both_sides_of_a_square():
    grammar = Grammar({"kind": "integer", "value": [5, 50]})
    cases = list(exhaustive_cases(grammar, "Count factors.", limit=64))
    values = {int(data) for _, data in cases}
    assert {8, 9, 10, 48, 49, 50} <= values
    assert not list(exhaustive_cases(grammar, "", limit=0))


def test_quotient_probe_respects_dependent_budget_constraint():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {
                    "fields": [
                        {"name": "n", "min": 1, "max": 10},
                        {"name": "budget", "min": "$n", "max": 30},
                    ]
                },
                {"fields": [{"name": "values", "count": "$n", "min": 1, "max": 30}]},
            ],
        }
    )
    cases = list(exhaustive_cases(grammar, "Find the minimum possible rate."))
    assert any(data == b"1 1\n2\n" for _, data in cases)
    assert all(grammar.valid(data) for _, data in cases)
    assert not list(exhaustive_cases(grammar, "Print the number of records."))


def test_segment_probes_include_exactly_one_unit_of_determinant():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {
                    "repeat": 2,
                    "fields": [
                        {
                            "name": "coord",
                            "count": 4,
                            "min": -(10**9),
                            "max": 10**9,
                        }
                    ],
                }
            ],
        }
    )
    statement = "Determine whether two segments intersect."
    cases = list(exhaustive_cases(grammar, statement))
    assert not any(name.endswith("points") for name, _ in cases)
    for name, data in cases:
        assert grammar.valid(data)
        if name != "segment_nearly_collinear_disjoint":
            continue
        sx, sy, tx, ty, ax, ay, bx, by = map(int, data.split())
        determinant = (bx - ax) * (ty - ay) - (by - ay) * (tx - ax)
        assert determinant == -1
        assert (sx, sy) != (tx, ty)
    assert any(name == "segment_nearly_collinear_disjoint" for name, _ in cases)
    assert not list(exhaustive_cases(grammar, statement, max_bytes=4))
    assert any(
        name == "segment_equal_points"
        for name, _ in exhaustive_cases(grammar, statement + " Zero-length allowed.")
    )


def test_segment_tool_respects_standalone_and_counted_record_layouts():
    from harness.probes import deterministic_cases, tool_applies, tool_cases

    coords = {"name": "coords", "min": -10, "max": 10}
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [{"fields": [{**coords, "count": 4}], "repeat": 2}],
        }
    )
    statement = "Count integer points where two segments intersect."
    assert tool_applies("segment_boundaries", grammar, statement)
    first = next(deterministic_cases(grammar, statement=statement))
    assert first[0] == "segment_fractional_crossing"
    assert all(
        grammar.valid(data)
        for _, data in tool_cases(grammar, "segment_boundaries", statement=statement)
    )

    counted = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "cases", "min": 2, "max": 5}]},
                {"fields": [{**coords, "count": 8}], "repeat": "$cases"},
            ],
        }
    )
    result = dict(tool_cases(counted, "segment_boundaries", statement=statement))
    assert result["segment_lines_cross_outside"].splitlines()[0] == b"2"
    assert all(counted.valid(data) for data in result.values())
    assert not tool_applies("segment_boundaries", counted, "Read numeric records.")
