"""Bounded correctness cases for daily intervals and zero-one knapsack."""

import re
from itertools import islice

DAILY = re.compile(
    r"сут(?:ки|ок|ках|оч)|круглосут|полу?ноч|midnight|daily|24\s*hours",
    re.IGNORECASE,
)
CLOCK = re.compile(
    r"час\w*[^.;\n]{0,45}минут|hours?[^.;\n]{0,45}minutes?", re.IGNORECASE
)
ALL_DAY = re.compile(
    r"(?:совпада\w*|рав(?:н|ен)\w*|equal|same)[^.;\n]{0,90}?"
    r"(?:круглосут|all\s+day|24\s*hours)",
    re.IGNORECASE,
)
WRAPPING = re.compile(
    r"следующ\w*\s+день|next\s+day|(?:may|can)\s+cross\s+midnight|"
    r"через\s+полу?ноч\w*\s+(?:возмож|разреш)",
    re.IGNORECASE,
)
KNAPSACK = re.compile(r"рюкзак|knapsack", re.IGNORECASE)
EXACT_ITEMS = re.compile(
    r"ровно\s+(?:`?[a-z]+`?|\d+)\s+(?:различн\w*\s+)?предмет\w*|"
    r"\bexactly\s+(?:`?[a-z]+`?|\d+)\s+(?:distinct\s+)?items\b",
    re.IGNORECASE,
)
REUSABLE_ITEMS = re.compile(
    r"неограниченн\w*\s+количеств|дробн\w*\s+рюкзак|(?:сколько\s+угодно|любое\s+количество)\s+раз|"
    r"\bunbounded\b|fractional",
    re.IGNORECASE,
)


def _numeric_fields(section, count, field_count=1):
    fields = section["fields"]
    if len(fields) != count or any(
        field.get("type", "int") != "int"
        or field.get("count", 1) != field_count
        or type(field["min"]) is not int
        or type(field["max"]) is not int
        or field["min"] > field["max"]
        for field in fields
    ):
        return None
    return fields


def _rows_data(rows):
    return ("\n".join(" ".join(map(str, row)) for row in rows) + "\n").encode()


def _clock_cases(sections, statement):
    if len(sections) != 2 or not DAILY.search(statement) or not CLOCK.search(statement):
        return
    header = _numeric_fields(sections[0], 1)
    times = _numeric_fields(sections[1], 4)
    if (
        not header
        or not times
        or sections[1].get("repeat") != "$" + header[0]["name"]
        or [(field["min"], field["max"]) for field in times]
        != [(0, 23), (0, 59), (0, 23), (0, 59)]
    ):
        return
    n_min, n_max = header[0]["min"], header[0]["max"]
    all_day = ALL_DAY.search(statement) is not None
    wrap = WRAPPING.search(statement) is not None
    patterns = [
        ("same_hour_open_interval", [(9 * 60 + 3, 9 * 60 + 6)]),
        ("one_minute_interval", [(10 * 60 + 17, 10 * 60 + 18)]),
        ("touching_clock_endpoints", [(45, 125), (125, 140)]),
        ("single_minute_intersection", [(45, 125), (124, 140)]),
        ("three_way_clock_intersection", [(10, 30), (20, 40), (25, 30)]),
    ]
    if all_day:
        patterns[:0] = [
            ("all_day_nonzero_endpoint", [(317, 317)]),
            ("all_day_and_ordinary", [(0, 0), (371, 373), (372, 372)]),
        ]
    if wrap:
        patterns.extend(
            [
                ("same_hour_next_day", [(6 * 60 + 40, 6 * 60 + 5)]),
                ("wraps_to_exact_midnight", [(1439, 0)]),
                ("crosses_midnight_one_minute_either_side", [(1439, 1)]),
                ("mixed_wrapped_and_ordinary", [(1430, 10), (1435, 5), (0, 7)]),
                ("wrapped_spans_two_pieces", [(1420, 20), (1410, 30)]),
                ("wrap_and_daytime_disjoint", [(1430, 10), (300, 400)]),
            ]
        )
    for name, intervals in patterns:
        if len(intervals) < n_min and all_day and n_min <= 16:
            intervals = [*intervals, *[(0, 0)] * (n_min - len(intervals))]
        if n_min <= len(intervals) <= n_max:
            yield (
                name,
                _rows_data(
                    [
                        (len(intervals),),
                        *[(*divmod(a, 60), *divmod(b, 60)) for a, b in intervals],
                    ]
                ),
            )


def _knapsack_cases(sections, statement):
    if (
        len(sections) != 3
        or not KNAPSACK.search(statement)
        or REUSABLE_ITEMS.search(statement)
        or any(section.get("repeat", 1) != 1 for section in sections)
        or not (header := _numeric_fields(sections[0], 2))
    ):
        return
    count, cap = header
    count_ref = "$" + count["name"]
    weights = _numeric_fields(sections[1], 1, count_ref)
    values = _numeric_fields(sections[2], 1, count_ref)
    if not weights or not values:
        return
    weight, value = weights[0], values[0]
    n_min, n_max = count["min"], count["max"]
    c_min, c_max = cap["min"], cap["max"]
    w_min, w_max = weight["min"], weight["max"]
    v_min, v_max = value["min"], value["max"]
    if min(n_min, w_min) < 1 or c_min < 0 or v_min < 0:
        return
    first = max(c_min, w_min)
    minimum_value = max(v_min, 1)
    alternate = min(v_max, minimum_value + 1)
    overweight = max(w_min, c_min + 1)
    patterns = [
        ("knapsack_no_item_fits", c_min, [(overweight, minimum_value)]),
        ("knapsack_one_item_exact_fit", first, [(first, minimum_value)]),
        (
            "knapsack_later_item_overweight",
            first,
            [(first, minimum_value), (first + 1, v_max)],
        ),
        (
            "knapsack_same_weight_better_value",
            first,
            [(first, minimum_value), (first, v_max)],
        ),
        ("knapsack_single_item_not_repeatable", 3 * first, [(first, minimum_value)]),
        (
            "knapsack_exact_combination",
            2 * first + 1,
            [(first, alternate), (first + 1, minimum_value)],
        ),
        (
            "knapsack_equal_value_different_weight",
            2 * first,
            [(first + 1, alternate), (first, alternate), (first, minimum_value)],
        ),
        (
            "knapsack_overlapping_weight_sums",
            2 * first + 1,
            [(first, 1), (first + 1, 5), (first + 1, 3), (2 * first + 1, 4)],
        ),
        ("knapsack_ratio_greedy_trap", 6, [(2, 5), (3, 7), (3, 7)]),
        ("knapsack_equal_total_value", 5, [(2, 4), (3, 6), (4, 10)]),
    ]
    for name, capacity, items in patterns:
        if len(items) < n_min <= 16 and capacity < w_max:
            items = [*items, *[(w_max, minimum_value)] * (n_min - len(items))]
        if (
            n_min <= len(items) <= n_max
            and c_min <= capacity <= c_max
            and all(w_min <= w <= w_max and v_min <= v <= v_max for w, v in items)
        ):
            weights_row, values_row = zip(*items, strict=True)
            yield name, _rows_data([(len(items), capacity), weights_row, values_row])


def _exact_items_cases(sections, statement):
    if len(sections) != 3 or not EXACT_ITEMS.search(statement):
        return
    header = sections[0]["fields"]
    if len(header) != 3 or any(
        field.get("type", "int") != "int" or field.get("count", 1) != 1
        for field in header
    ):
        return
    count, picks, capacity = (field["name"].lower() for field in header)
    if (
        count not in {"n", "count", "items"}
        or picks not in {"k", "p", "picks", "quota"}
        or capacity not in {"capacity", "cap", "limit", "w"}
    ):
        return
    count_ref = "$" + header[0]["name"]
    if not _numeric_fields(sections[1], 1, count_ref) or not _numeric_fields(
        sections[2], 1, count_ref
    ):
        return
    for name, take, limit, weights, values in (
        ("quota_negative_intermediate", 2, 2, (1, 1, 1), (-3, -2, -1)),
        ("quota_later_state_improvement", 2, 4, (2, 2, 2), (1, 3, 5)),
        ("quota_no_feasible_subset", 2, 3, (2, 2, 3), (5, 4, 3)),
        ("quota_cannot_reuse_light_item", 2, 4, (2, 3, 4), (9, 3, 1)),
    ):
        yield name, _rows_data(((len(weights), take, limit), weights, values))


def schedule_and_knapsack_cases(grammar, samples, statement, *, max_bytes):
    """Yield distinct, grammar-valid small planning instances."""
    if grammar is None or grammar.spec["kind"] != "rows":
        return
    sections = grammar.spec["sections"]
    if sections[0].get("repeat", 1) != 1:
        return
    seen = {tuple(sample.split()) for sample in islice(samples, 3)}
    for factory in (_clock_cases, _knapsack_cases, _exact_items_cases):
        for name, data in factory(sections, statement):
            key = tuple(data.split())
            if len(data) <= max_bytes and key not in seen and grammar.valid(data):
                seen.add(key)
                yield name, data
