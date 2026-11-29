"""Exercise relationships between two independent numeric input fields."""

import re
from dataclasses import dataclass
from itertools import chain, combinations, zip_longest
from math import isqrt

from .inputs import EXPANDED_INPUT_BYTES
from .rows import bound

MAX_PROBES = 48
MAX_SAMPLE_TOKENS = 64
MAX_FIELDS_PER_GROUP = 6
KNAPSACK = re.compile(r"\b(?:knapsack|рюкзак\w*)\b", re.IGNORECASE)
BUNDLES = re.compile(
    r"\b(?:bundles?|packages?|denominations?|cards?|карточ\w*|пакет\w*|достоинств\w*)\b",
    re.IGNORECASE,
)
POWER_PRICES = re.compile(
    r"\b1\s*,\s*2\s*,\s*4\b|powers of two|степен\w* двойк\w*", re.IGNORECASE
)

ROUND_ROBIN = re.compile(
    r"\b(?:round[- ]robin|each team plays (?:each of )?the others|кажд\w* сыграл\w* с кажд\w*)\b",
    re.IGNORECASE,
)
SCORE_RULES = (
    re.compile(r"\b(?:win|victory|побед\w*)[^.\n]{0,40}\b2\b", re.IGNORECASE),
    re.compile(r"\b(?:draw|tie|нич\w*)[^.\n]{0,40}\b1\b", re.IGNORECASE),
    re.compile(r"\b(?:loss|defeat|пораж\w*)[^.\n]{0,40}\b0\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class Field:
    line: int
    column: int
    minimum: int
    maximum: int

    def accepts(self, value):
        return self.minimum <= value <= self.maximum


def _input_bytes(sample):
    if isinstance(sample, dict):
        sample = sample.get("input")
    return sample.encode() if isinstance(sample, str) else sample


def _structural_fields(sections):
    # Changing data mentioned in a cardinality or bound can invalidate other fields.
    return {
        value[1:]
        for section in sections
        for value in (
            section.get("repeat"),
            *(
                field.get(key)
                for field in section["fields"]
                for key in ("count", "min", "max")
            ),
        )
        if isinstance(value, str) and value.startswith("$")
    }


def _row_fields(sections, lines):
    names = {}
    protected = _structural_fields(sections)
    eligible = []
    line_index = 0
    for section in sections:
        repeats = bound(section.get("repeat", 1), names)
        independent = type(section.get("repeat", 1)) is int
        for _ in range(repeats):
            column = 0
            for field in section["fields"]:
                count = bound(field.get("count", 1), names)
                low = bound(field["min"], names)
                high = bound(field["max"], names)
                numeric = field.get("type", "int") == "int"
                name = field["name"]
                if numeric and independent and name not in protected and low < high:
                    eligible.extend(
                        Field(line_index, index, low, high)
                        for index in range(column, column + count)
                    )
                if count == 1 and numeric:
                    names[name] = int(lines[line_index][column])
                column += count
            line_index += 1
    return [eligible]


def _array_fields(spec, lines):
    locations = [
        (line, col) for line, row in enumerate(lines) for col, _ in enumerate(row)
    ]
    tokens = [lines[line][col] for line, col in locations]
    cases = int(tokens[0]) if "cases" in spec else 1
    offset = int("cases" in spec)
    low, high = spec["value"]
    groups = []
    for _ in range(cases):
        size = int(tokens[offset])
        start, end = offset + 1, offset + size + 1
        groups.append(
            [Field(line, column, low, high) for line, column in locations[start:end]]
        )
        offset = end
    return groups


def _sample_pairs(grammar, lines):
    spec = grammar.spec
    groups = (
        _row_fields(spec["sections"], lines)
        if spec["kind"] == "rows"
        else _array_fields(spec, lines)
    )
    for fields in groups:
        if len(fields) > MAX_FIELDS_PER_GROUP:
            middle = len(fields) // 2
            by_magnitude = sorted(
                fields, key=lambda f: -abs(int(lines[f.line][f.column]))
            )
            representatives = (
                fields[0],
                fields[-1],
                fields[middle],
                *by_magnitude[:2],
                fields[1],
                fields[-2],
                fields[middle - 1],
            )
            fields = list(dict.fromkeys(representatives))[:MAX_FIELDS_PER_GROUP]
            fields.sort(key=lambda f: (f.line, f.column))
        yield from combinations(fields, 2)


def _pair_values(left, right, previous_left, previous_right, phase):
    lo, hi = max(left.minimum, right.minimum), min(left.maximum, right.maximum)
    shared = []
    if lo <= hi:
        for anchor in dict.fromkeys((0, lo, hi, previous_left, previous_right, 1, -1)):
            anchor = min(max(anchor, lo), hi)
            shared.extend(
                (
                    ("interaction_equal", anchor, anchor),
                    ("interaction_near", anchor, anchor + 1),
                    ("interaction_near_reversed", anchor + 1, anchor),
                    ("interaction_near", anchor - 1, anchor),
                    ("interaction_near_reversed", anchor, anchor - 1),
                )
            )

    extremes = [
        ("interaction_extremes", left.minimum, right.maximum),
        ("interaction_extremes", left.maximum, right.minimum),
        ("interaction_extremes", left.minimum, right.minimum),
        ("interaction_extremes", left.maximum, right.maximum),
    ]
    divisibility = []
    limit = max(
        abs(left.minimum), abs(left.maximum), abs(right.minimum), abs(right.maximum)
    )
    near_power = 1 << max(0, limit.bit_length() - 2)
    factors = tuple(
        dict.fromkeys(
            (
                2,
                3,
                previous_left,
                previous_right,
                min(left.maximum // 2, right.maximum),
                min(right.maximum // 2, left.maximum),
                near_power,
                -2,
                -3,
            )
        )
    )
    for factor in factors:
        if factor == 0:
            continue
        for distance in (0, -1, 1):
            name = (
                "interaction_divisible"
                if distance == 0
                else "interaction_division_neighbor"
            )
            divisibility.extend(
                (
                    (name, 2 * factor + distance, factor),
                    (name, factor, 2 * factor + distance),
                )
            )

    product_boundaries = []
    for bits in (32, 64):
        root = isqrt((1 << (bits - 1)) - 1)
        product_boundaries.extend(
            (
                ("interaction_product_threshold", root + 1, root + 2),
                ("interaction_product_threshold", root + 2, root + 1),
                ("interaction_product_threshold", root - 1, root),
                ("interaction_product_threshold", -root - 1, root + 2),
            )
        )

    # Rotate priorities across pairs so a wide row still tries each relation
    # within the global case limit.
    groups = (shared, extremes, divisibility, product_boundaries)
    groups = groups[phase:] + groups[:phase]
    for row in zip_longest(*groups):
        yield from (entry for entry in row if entry is not None)


def _candidate_values(lines, left, right, phase):
    original_left = int(lines[left.line][left.column])
    original_right = int(lines[right.line][right.column])
    for name, a, b in _pair_values(left, right, original_left, original_right, phase):
        if a == original_left or b == original_right:
            continue
        if not left.accepts(a) or not right.accepts(b):
            continue
        changed = [row.copy() for row in lines]
        changed[left.line][left.column] = str(a)
        changed[right.line][right.column] = str(b)
        yield name, ("\n".join(" ".join(row) for row in changed) + "\n").encode()


def _knapsack_collision(spec, statement):
    if spec["kind"] != "rows" or not KNAPSACK.search(statement):
        return
    sections = spec["sections"]
    if len(sections) != 3 or any(row.get("repeat", 1) != 1 for row in sections):
        return
    if [len(row["fields"]) for row in sections] != [2, 1, 1]:
        return
    count, capacity = sections[0]["fields"]
    weights, values = (row["fields"][0] for row in sections[1:])
    if not all(
        field.get("type", "int") == "int"
        and type(field["min"]) is int
        and type(field["max"]) is int
        for field in (count, capacity, weights, values)
    ):
        return
    count_ref = "$" + count["name"]
    if (
        any(field.get("count") != count_ref for field in (weights, values))
        or any(field.get("count", 1) != 1 for field in (count, capacity))
        or not {"weight", "weights", "mass", "masses", "w"} & {weights["name"]}
        or not {
            "value",
            "values",
            "cost",
            "costs",
            "price",
            "prices",
            "profit",
            "profits",
            "v",
            "c",
        }
        & {values["name"]}
    ):
        return
    n = max(2, count["min"])
    weight = max(1, weights["min"], capacity["min"])
    low_value, high_value = values["min"], values["max"]
    if (
        n > min(8, count["max"])
        or weight > min(weights["max"], capacity["max"])
        or low_value == high_value
    ):
        return
    weight_row = str(weight) + " "
    for increasing in (True, False):
        prices = [low_value] * (n - 1) + [high_value]
        if not increasing:
            prices.reverse()
        yield (
            "interaction_same_weight_different_value",
            (
                f"{n} {weight}\n"
                + (weight_row * n).rstrip()
                + "\n"
                + " ".join(map(str, prices))
                + "\n"
            ).encode(),
        )


def _power_priced_bundles(spec, statement):
    if (
        spec["kind"] != "rows"
        or not BUNDLES.search(statement)
        or not POWER_PRICES.search(statement)
    ):
        return
    sections = spec["sections"]
    if len(sections) != 2 or any(
        row.get("repeat", 1) != 1 or len(row["fields"]) != 1 for row in sections
    ):
        return
    demand, bundle = (row["fields"][0] for row in sections)
    size = bundle.get("count")
    if (
        demand.get("count", 1) != 1
        or type(size) is not int
        or not 3 <= size <= 64
        or not all(
            field.get("type", "int") == "int"
            and type(field["min"]) is int
            and type(field["max"]) is int
            for field in (demand, bundle)
        )
    ):
        return

    # Price ratios are 1:2:4. Move demand around the capacity of two medium
    # bundles, and compare a large bundle whose capacity is almost as high.
    unit = max(1, bundle["min"])
    for input_basis in (unit, 2 * unit):
        mid = 4 * input_basis
        large = 2 * mid - input_basis
        for goal in (2 * mid + input_basis, 2 * mid, 2 * mid - input_basis):
            if demand["min"] <= goal <= demand["max"] and large <= bundle["max"]:
                volumes = (input_basis, mid, large, *((unit,) * (size - 3)))
                yield (
                    "interaction_bundle_rounding",
                    (str(goal) + "\n" + " ".join(map(str, volumes)) + "\n").encode(),
                )


def _round_robin_profiles(spec, statement):
    if (
        spec["kind"] != "rows"
        or not ROUND_ROBIN.search(statement)
        or not all(rule.search(statement) for rule in SCORE_RULES)
    ):
        return
    sections = spec["sections"]
    if len(sections) != 2 or any(
        row.get("repeat", 1) != 1 or len(row["fields"]) != 1 for row in sections
    ):
        return
    teams, scores = (row["fields"][0] for row in sections)
    if (
        teams.get("count", 1) != 1
        or scores.get("count") != "$" + teams["name"]
        or any(field.get("type", "int") != "int" for field in (teams, scores))
        or type(teams["min"]) is not int
        or type(teams["max"]) is not int
    ):
        return

    def input_from(scores):
        return (str(len(scores)) + "\n" + " ".join(map(str, scores)) + "\n").encode()

    # Within each cohort every game is a draw. The first tied cohort can
    # win all cross-cohort games, or just a regular subset of these games.
    for width in (2, 3, 4):
        for others in (1, width):
            size = width + others
            base = size - 1
            if teams["min"] <= size <= teams["max"]:
                yield (
                    "interaction_tournament_two_cohorts",
                    input_from([base + others] * width + [base - width] * others),
                )

        size = 2 * width
        base = size - 1
        for wins in dict.fromkeys((1, max(1, width - 1))):
            tied_groups = [base + wins] * width + [base - wins] * width
            if teams["min"] <= size <= teams["max"]:
                yield "interaction_tournament_balanced_cohorts", input_from(tied_groups)
            # A standout team beats everybody; the original group scores stay the same.
            if teams["min"] <= size + 1 <= teams["max"]:
                yield (
                    "interaction_tournament_standout",
                    input_from([2 * size, *tied_groups]),
                )


def interaction_cases(grammar, samples, statement, *, max_bytes=EXPANDED_INPUT_BYTES):
    """Yield bounded pair changes in a recognized numeric sample layout."""
    if (
        grammar is None
        or grammar.spec["kind"] not in {"array", "rows"}
        or max_bytes < 1
    ):
        return
    seen = set()
    for name, data in chain(
        _knapsack_collision(grammar.spec, statement),
        _power_priced_bundles(grammar.spec, statement),
        _round_robin_profiles(grammar.spec, statement),
    ):
        if (
            len(data) <= max_bytes
            and data not in seen
            and grammar.valid(data, expanded=True)
        ):
            seen.add(data)
            yield name, data
    emitted = len(seen)
    active = []
    for sample in samples:
        data = _input_bytes(sample)
        if not isinstance(data, bytes) or len(data) > min(max_bytes, 4096):
            continue
        if len(data.split()) > MAX_SAMPLE_TOKENS or not grammar.valid(
            data, expanded=True
        ):
            continue
        lines = [line.split() for line in data.decode().splitlines()]
        seen.add(data)
        for left, right in _sample_pairs(grammar, lines):
            active.append(_candidate_values(lines, left, right, len(active) % 4))
            if len(active) >= MAX_PROBES:
                break
        if len(active) >= MAX_PROBES:
            break

    while active:
        next_round = []
        for stream in active:
            for name, data in stream:
                if (
                    len(data) > max_bytes
                    or data in seen
                    or not grammar.valid(data, expanded=True)
                ):
                    continue
                seen.add(data)
                yield name, data
                emitted += 1
                if emitted >= MAX_PROBES:
                    return
                next_round.append(stream)
                break
        active = next_round
