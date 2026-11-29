from harness.inputs import Grammar
from harness.planning_probes import schedule_and_knapsack_cases


def _field(name, low, high, count=1):
    return {"name": name, "min": low, "max": high, "count": count}


def _clock():
    return Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [_field("n", 1, 1000)]},
                {
                    "repeat": "$n",
                    "fields": [
                        _field("start_h", 0, 23),
                        _field("start_m", 0, 59),
                        _field("end_h", 0, 23),
                        _field("end_m", 0, 59),
                    ],
                },
            ],
        }
    )


def _knapsack():
    return Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [_field("n", 1, 100), _field("capacity", 1, 100)]},
                {"fields": [_field("weight", 1, 50, "$n")]},
                {"fields": [_field("value", 1, 50, "$n")]},
            ],
        }
    )


def test_clock_probes_cover_daily_edges_and_distinct_examples():
    grammar = _clock()
    sample = b"1\n10 17 10 18\n"
    statement = "В течение суток вводятся часы и минуты работы. Переход через полночь возможен. Равенство означает круглосуточно."
    cases = dict(
        schedule_and_knapsack_cases(grammar, [sample], statement, max_bytes=1024)
    )
    assert all(
        grammar.valid(data) and data.split() != sample.split()
        for data in cases.values()
    )
    assert cases["all_day_nonzero_endpoint"] == b"1\n5 17 5 17\n"
    assert cases["same_hour_next_day"] == b"1\n6 40 6 5\n"
    assert cases["touching_clock_endpoints"] == b"2\n0 45 2 5\n2 5 2 20\n"
    assert "one_minute_interval" not in cases


def test_knapsack_probes_have_impossible_exact_value_order_and_ties():
    grammar = _knapsack()
    cases = dict(
        schedule_and_knapsack_cases(grammar, [], "Рюкзак: стоимость.", max_bytes=1024)
    )
    assert all(grammar.valid(data) for data in cases.values())
    assert cases["knapsack_no_item_fits"] == b"1 1\n2\n1\n"
    assert cases["knapsack_one_item_exact_fit"] == b"1 1\n1\n1\n"
    assert cases["knapsack_same_weight_better_value"] == b"2 1\n1 1\n1 50\n"
    assert cases["knapsack_equal_total_value"] == b"3 5\n2 3 4\n4 6 10\n"


def test_planning_tool_skips_ambiguous_and_unbounded_layouts():
    assert not list(
        schedule_and_knapsack_cases(_clock(), [], "Four numbers", max_bytes=1024)
    )
    assert not list(
        schedule_and_knapsack_cases(
            _knapsack(), [], "Unbounded knapsack", max_bytes=1024
        )
    )
    assert not list(schedule_and_knapsack_cases(_knapsack(), [], "Рюкзак", max_bytes=3))


def test_exact_item_quota_keeps_negative_reachable_states():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {
                    "fields": [
                        _field("n", 1, 5),
                        _field("k", 1, "$n"),
                        _field("cap", 1, 5),
                    ]
                },
                {"fields": [_field("weight", 1, 5, "$n")]},
                {"fields": [_field("value", -10, 10, "$n")]},
            ],
        }
    )
    cases = dict(
        schedule_and_knapsack_cases(
            grammar, [], "Choose exactly k distinct items.", max_bytes=1024
        )
    )
    assert cases["quota_negative_intermediate"] == b"3 2 2\n1 1 1\n-3 -2 -1\n"
    assert all(grammar.valid(data) for data in cases.values())
