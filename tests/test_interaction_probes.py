from harness.inputs import Grammar
from harness.interaction_probes import interaction_cases


def field(name, minimum, maximum, **optional):
    return {"name": name, "min": minimum, "max": maximum, **optional}


def test_interactions_cover_relations_and_change_both_numeric_fields():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [{"fields": [field("a", -99, 99), field("b", -99, 99)]}],
        }
    )
    probes = list(interaction_cases(grammar, [b"17 23\n"], ""))
    assert len(probes) <= 48
    seen = set()
    for name, data in probes:
        seen.add(name)
        a, b = map(int, data.split())
        assert a != 17 and b != 23
        assert grammar.valid(data)
        if name == "interaction_equal":
            assert a == b
    assert {
        "interaction_equal",
        "interaction_divisible",
        "interaction_extremes",
    } <= seen
    assert not list(interaction_cases(grammar, [b"17 23\n"], "", max_bytes=5))


def test_interactions_preserve_structural_counts_and_dependent_bounds():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [field("n", 1, 10), field("budget", 0, 100)]},
                {"fields": [field("value", 1, 30, count="$n")]},
                {"fields": [field("request", 1, "$budget")]},
            ],
        }
    )
    probes = list(interaction_cases(grammar, ["3 9\n3 4 5\n7\n"], ""))
    assert probes
    assert all(data.startswith(b"3 9\n") for _, data in probes)
    assert all(grammar.valid(data) for _, data in probes)


def test_interactions_do_not_mix_cases_or_break_array_constraints():
    grammar = Grammar(
        {
            "kind": "array",
            "size": [2, 4],
            "value": [-9, 9],
            "cases": [1, 3],
            "sorted": True,
            "distinct": True,
        }
    )
    example = "2\n3\n-1 2 4\n2\n-4 7\n"
    probes = list(interaction_cases(grammar, [example], ""))
    assert probes
    for _, data in probes:
        assert grammar.valid(data)
        old, new = example.splitlines(), data.decode().splitlines()
        assert [old[i] for i in (0, 1, 3)] == [new[i] for i in (0, 1, 3)]
        assert (old[2] == new[2]) ^ (old[4] == new[4])


def test_wide_numeric_sample_rotates_relationships_before_the_global_limit():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [{"fields": [field(f"v{i}", -100, 100) for i in range(6)]}],
        }
    )
    names = {name for name, _ in interaction_cases(grammar, ["8 9 10 11 12 13\n"], "")}
    assert {
        "interaction_equal",
        "interaction_near",
        "interaction_extremes",
        "interaction_divisible",
    } <= names


def test_product_pairs_exercise_both_sides_of_signed_multiplication_limits():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [{"fields": [field("a", 1, 10**9), field("b", 1, 10**9)]}],
        }
    )
    products = [
        a * b
        for name, data in interaction_cases(grammar, ["12 14\n"], "")
        if name == "interaction_product_threshold"
        for a, b in [tuple(map(int, data.split()))]
    ]
    assert min(products) < (1 << 31) - 1 < max(products)


def test_fixed_width_repeated_rows_allow_pairs_across_independent_rows():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [{"repeat": 2, "fields": [field("value", -9, 9)]}],
        }
    )
    probes = list(interaction_cases(grammar, ["2\n4\n"], ""))
    assert probes
    assert all(
        grammar.valid(data) and len(data.splitlines()) == 2 for _, data in probes
    )


def test_equal_weights_compete_for_one_slot_in_knapsack():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [field("n", 1, 20), field("capacity", 1, 20)]},
                {"fields": [field("weight", 1, 10, count="$n")]},
                {"fields": [field("profit", 1, 10, count="$n")]},
            ],
        }
    )
    probes = list(interaction_cases(grammar, [], "Maximize value in the knapsack."))
    assert len(probes) == 2
    for name, data in probes:
        assert name == "interaction_same_weight_different_value"
        n, capacity, weight1, weight2, profit1, profit2 = map(int, data.split())
        assert n == 2 and capacity == weight1 == weight2 and profit1 != profit2
        assert grammar.valid(data)


def test_power_priced_bundles_check_remainders_around_exact_capacity():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [field("demand", 1, 200)]},
                {"fields": [field("units", 1, 200, count=10)]},
            ],
        }
    )
    statement = "Packages cost 1, 2, 4, and further powers of two."
    cases = list(interaction_cases(grammar, [], statement))
    assert cases
    for name, data in cases:
        assert name == "interaction_bundle_rounding"
        goal, small, medium, large, *_ = map(int, data.split())
        assert large == 2 * medium - small
        assert abs(goal - 2 * medium) <= small
        assert grammar.valid(data)


def test_tournament_profiles_are_feasible_and_contain_nontrivial_ties():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [field("n", 1, 20)]},
                {"fields": [field("scores", 0, 40, count="$n")]},
            ],
        }
    )
    statement = "In a round-robin tournament a win is worth 2, a draw 1, and a loss 0."
    profiles = [
        list(map(int, data.split()))
        for _, data in interaction_cases(grammar, [], statement)
    ]
    assert profiles
    assert any([5, 8, 4, 4, 2, 2] == profile for profile in profiles)
    for n, *scores in profiles:
        assert len(scores) == n
        assert scores == sorted(scores, reverse=True)
        assert sum(scores) == n * (n - 1)
        assert all(sum(scores[-k:]) >= k * (k - 1) for k in range(1, n + 1))
