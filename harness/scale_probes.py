"""Scale coordinates together so geometric relations survive a sample mutation."""

import random
import re
from itertools import islice

from .rows import bound

GEOMETRY = re.compile(
    r"координат|на\s+плоскости|точк\w+\s+на\s+прямой|"
    r"\b(?:coordinates?|cartesian|plane|geometr\w*)\b",
    re.IGNORECASE,
)
AXIS = re.compile(r"(?:coord_)?([xyz])(?:_?(?:[0-9]+|coord))?|[a-z]+_([xyz])")
DIMENSION = {
    "x": {"w", "width", "max_x"},
    "y": {"l", "length", "max_y"},
    "z": {"h", "height", "max_z"},
}
INTEGER = re.compile(r"-?[0-9]{1,35}")
POWER = r"([0-9]{1,12})(?:\s*\^\s*\{?([0-9]{1,2})\}?)?"
COORDINATE_CAP = re.compile(
    r"(?:координат\w*|coordinates?)\b[^.!?;\n]{0,140}?"
    r"(?:не\s+превыша\w*|не\s+больше|at\s+most|up\s+to)"
    r"\s*\$?\s*" + POWER,
    re.IGNORECASE,
)
FOOTPRINT_CAP = re.compile(r"\bW\s*,\s*L\s*(?:\\leq?|≤|<=)\s*\$?\s*" + POWER)
BLOCK_LAYOUT = (
    re.compile(r"\(\s*x_?\{?1\}?\s*,\s*y_?\{?1\}?\s*,\s*z_?\{?1\}?\s*\)"),
    re.compile(r"\(\s*x_?\{?2\}?\s*,\s*y_?\{?2\}?\s*,\s*z_?\{?2\}?\s*\)"),
)
LE = r"(?:\\leq?|≤|<=)"
COUNT_BOUNDS = re.compile(
    POWER + r"\s*" + LE + r"\s*`?n`?\s*" + LE + r"\s*" + POWER,
    re.IGNORECASE,
)
VERTICAL_BOUNDS = re.compile(
    POWER + r"\s*" + LE + r"\s*z_?\{?1\}?\s*<\s*z_?\{?2\}?\s*" + LE + r"\s*" + POWER,
    re.IGNORECASE,
)
DISTINCT_POINTS = re.compile(
    r"(?:точ(?:к|ек)\w*|points?)\b[^.!?;\n]{0,60}?\b(?:различн\w*|distinct)\b|"
    r"(?:различн\w*|distinct)\s+(?:точ(?:к|ек)\w*|points?)\b",
    re.IGNORECASE,
)
SIGNED_COORDINATES = re.compile(r"по\s+модулю|absolute\s+value", re.IGNORECASE)


def _guidance_limit(pattern, statement):
    match = pattern.search(statement)
    if not match:
        return None
    return _parse_bound(*match.groups())


def _parse_bound(base, exponent):
    value = int(base)
    return value ** int(exponent) if exponent is not None else value


def _interval(pattern, statement):
    match = pattern.search(statement)
    if match is None:
        return None
    a, power_a, b, power_b = match.groups()
    low, high = _parse_bound(a, power_a), _parse_bound(b, power_b)
    return (low, high) if low <= high else None


def _typed_plan(rows, grammar, geometry):
    if grammar is None or grammar.spec["kind"] != "rows":
        return (), None
    positions = {}
    fields = {}
    dimensions = set()
    names = {}
    row = 0
    try:
        for section in grammar.spec["sections"]:
            for _ in range(bound(section.get("repeat", 1), names)):
                column = 0
                for field in section["fields"]:
                    name = field["name"]
                    count = bound(field.get("count", 1), names)
                    if count < 0 or column + count > len(rows[row]):
                        return (), None
                    if field.get("type", "int") == "int":
                        low = bound(field["min"], names)
                        high = bound(field["max"], names)
                        axis = AXIS.fullmatch(name)
                        for index in range(column, column + count):
                            value = int(rows[row][index])
                            fields[row, index] = (name, field, value, low, high)
                            if axis and (geometry or "coord" in name):
                                positions[row, index] = value
                                supported = DIMENSION[axis[1] or axis[2]]
                                for limit in (field["min"], field["max"]):
                                    if (
                                        isinstance(limit, str)
                                        and limit.startswith("$")
                                        and limit[1:] in supported
                                    ):
                                        dimensions.add(limit[1:])
                            if count == 1:
                                names[name] = value
                    column += count
                if column != len(rows[row]):
                    return (), None
                row += 1
    except (IndexError, ValueError):
        return (), None
    if row != len(rows):
        return (), None

    cap = None
    scaled_names = dimensions | {fields[pos][0] for pos in positions}
    for pos, (name, rule, value, low, high) in fields.items():
        if name in dimensions:
            positions[pos] = value
        if pos not in positions or value == 0:
            continue
        limit = rule["max"] if value > 0 else rule["min"]
        if isinstance(limit, str) and limit[1:] in scaled_names:
            continue
        maximum = high // value if value > 0 else low // value
        cap = maximum if cap is None else min(cap, maximum)
    return tuple(positions.items()), cap


def _aligned_footprint(rows, statement):
    header, *blocks = rows
    if (
        len(header) != 3
        or not blocks
        or min(header[1:]) < 1
        or len(blocks) != header[0]
        or not all(len(row) == 6 for row in blocks)
        or not all(pattern.search(statement) for pattern in BLOCK_LAYOUT)
    ):
        return (), None
    _, width, length = header
    if not all(
        0 <= x1 < x2 <= width and 0 <= y1 < y2 <= length and 0 <= z1 < z2
        for x1, y1, z1, x2, y2, z2 in blocks
    ):
        return (), None
    positions = [((0, 1), width), ((0, 2), length)]
    positions.extend(
        ((i, j), row[j]) for i, row in enumerate(blocks, 1) for j in (0, 1, 3, 4)
    )
    maximum = _guidance_limit(FOOTPRINT_CAP, statement)
    return positions, maximum // max(width, length) if maximum is not None else None


def _literal_plan(rows, statement):
    if not all(INTEGER.fullmatch(token) for row in rows for token in row):
        return (), None
    numbers = [list(map(int, row)) for row in rows]
    positions, cap = _aligned_footprint(numbers, statement)
    if positions:
        return positions, cap
    header, *points = numbers
    if (
        len(header) == 1
        and len(points) == header[0]
        and points
        and len(points[0]) in (2, 3)
        and all(len(row) == len(points[0]) for row in points)
    ):
        positions = [
            ((i, j), value)
            for i, row in enumerate(points, 1)
            for j, value in enumerate(row)
        ]
    elif len(numbers) == 1 and len(header) in (4, 6, 8):
        positions = [((0, j), value) for j, value in enumerate(header)]
    else:
        return (), None
    maximum = _guidance_limit(COORDINATE_CAP, statement)
    magnitude = max(abs(value) for _, value in positions)
    return (
        positions,
        maximum // magnitude if maximum is not None and magnitude else None,
    )


def scale_cases(grammar, samples, statement, *, max_bytes):
    """Yield bounded sample homotheties. Validator-only tasks check them downstream."""
    seen = set()
    geometry = GEOMETRY.search(statement) is not None
    for sample in islice(samples, 3):
        if not sample or len(sample) > min(max_bytes, 16_384):
            continue
        if grammar is not None and not grammar.valid(sample, expanded=True):
            continue
        try:
            rows = [line.split() for line in sample.decode().splitlines()]
        except UnicodeDecodeError:
            continue
        if not rows or any(not row for row in rows):
            continue
        positions, cap = _typed_plan(rows, grammar, geometry)
        if not positions and geometry:
            positions, cap = _literal_plan(rows, statement)
        if not any(value for _, value in positions):
            continue
        factors = (1000, 10, 2) if cap is None else (cap, 2, 10)
        for factor in dict.fromkeys(factors):
            if factor < 2 or (cap is not None and factor > cap):
                continue
            scaled = [row.copy() for row in rows]
            for (i, j), value in positions:
                scaled[i][j] = str(value * factor)
            data = ("\n".join(" ".join(line) for line in scaled) + "\n").encode()
            if (
                len(data) <= max_bytes
                and data not in seen
                and (grammar is None or grammar.valid(data, expanded=True))
            ):
                seen.add(data)
                yield "scaled_coordinates", data


def _pack_geometric_rows(rows, minimum, suffix, max_bytes, *, reverse=False):
    parts = []
    size = 0
    for row in rows:
        count = len(parts) + 1
        if len(str(count)) + len(suffix) + 1 + size + len(row) > max_bytes:
            break
        parts.append(row)
        size += len(row)
    if len(parts) < minimum:
        return None
    return (
        str(len(parts)).encode()
        + suffix
        + b"\n"
        + b"".join(reversed(parts) if reverse else parts)
    )


def _point_cap(rows, statement):
    header, *points = rows
    if (
        len(header) == 1
        and len(points) == header[0]
        and points
        and all(len(point) == 2 for point in points)
        and DISTINCT_POINTS.search(statement)
        and SIGNED_COORDINATES.search(statement)
    ):
        return _guidance_limit(COORDINATE_CAP, statement)
    return None


def _point_grid(rows, statement, minimum, maximum, max_bytes):
    cap = _point_cap(rows, statement)
    if not cap or cap > 10**8:
        return None
    side = 2 * cap + 1
    population = side * side
    count = min(maximum, population, max_bytes // 4)
    if count < minimum:
        return None

    # Sample catalogue indices instead of resampling coincident points.
    entries = random.Random(27).sample(range(population), count)
    pairs = (divmod(point, side) for point in entries)
    return _pack_geometric_rows(
        (f"{x - cap} {y - cap}\n".encode() for x, y in pairs),
        minimum,
        b"",
        max_bytes,
    )


def _cuboid_stack(rows, statement, minimum, maximum, max_bytes):
    footprint, _ = _aligned_footprint(rows, statement)
    vertical = _interval(VERTICAL_BOUNDS, statement)
    if not footprint or not vertical:
        return None
    z_min, z_max = vertical
    _, width, length = rows[0]
    count = min(maximum, (z_max - z_min + 1) // 2)
    if count < minimum:
        return None

    # The strict gap between successive layers also excludes face overlap.
    return _pack_geometric_rows(
        (
            f"0 0 {z_min + 2 * i} {width} {length} {z_min + 2 * i + 1}\n".encode()
            for i in range(count)
        ),
        minimum,
        f" {width} {length}".encode(),
        max_bytes,
        reverse=True,
    )


def _geometry_sample_rows(samples, max_bytes):
    for sample in islice(samples, 3):
        if not sample or len(sample) > min(max_bytes, 16_384):
            continue
        try:
            lines = [line.split() for line in sample.decode().splitlines()]
        except UnicodeDecodeError:
            continue
        if lines and all(
            line and all(INTEGER.fullmatch(token) for token in line) for line in lines
        ):
            yield [list(map(int, line)) for line in lines]


def geometry_max_cases(grammar, samples, statement, *, max_bytes):
    """Yield large cases only for explicit, compatible point or cuboid formats."""
    limits = _interval(COUNT_BOUNDS, statement)
    if not limits or not GEOMETRY.search(statement):
        return
    minimum, maximum = limits
    minimum = max(1, minimum)
    generated = set()
    for rows in _geometry_sample_rows(samples, max_bytes):
        for name, build in (
            ("max_distinct_point_grid", _point_grid),
            ("max_disjoint_cuboid_stack", _cuboid_stack),
        ):
            if name in generated:
                continue
            data = build(rows, statement, minimum, maximum, max_bytes)
            if data and (grammar is None or grammar.valid(data, expanded=True)):
                generated.add(name)
                yield name, data


def _small_point_shapes(cap):
    # Wide points magnify rounding errors. Label order affects color reconstruction.
    yield "wide_right_triangle", ((-cap, -cap), (cap, -cap), (-cap, cap))
    yield "collinear_unequal_gaps", ((0, 0), (1, 0), (4, 0), (7, 0))
    yield "near_collinear", ((-cap, -1), (0, 0), (cap, 1), (cap, 2))
    yield "four_corners", ((-2, -2), (2, -2), (2, 2), (-2, 2))
    yield "close_clusters", ((-8, 0), (-7, 0), (-8, 1), (0, 0), (7, 0), (8, 0), (8, 1))
    for scale in (1, 3, 11):
        left, right, apex = (-3 * scale, 0), (3 * scale, 0), (0, 4 * scale)
        yield "isosceles_base_first", (left, right, apex)
        yield "isosceles_apex_first", (apex, left, right)
    yield "diamond_and_center", ((0, 0), (2, 0), (0, 2), (-2, 0), (0, -2))


def _small_cuboid_shapes(width, length, z_min, z_max):
    if width < 2 and length < 2:
        return
    if width >= 2:
        left = (0, 0, width // 2, length)
        right = (width // 2, 0, width, length)
    else:
        left = (0, 0, width, length // 2)
        right = (0, length // 2, width, length)
    whole = (0, 0, width, length)

    def slab(rect, bottom, top):
        x1, y1, x2, y2 = rect
        return (x1, y1, z_min + bottom, x2, y2, z_min + top)

    if z_max - z_min >= 4:
        yield (
            "smaller_cover_at_later_height",
            (
                slab(left, 0, 2),
                slab(right, 0, 2),
                slab(whole, 3, 4),
            ),
        )
        yield "cover_after_old_events", (slab(left, 0, 1), slab(whole, 3, 4))
    if z_max - z_min >= 2:
        yield "touching_layers_without_overlap", (slab(left, 0, 1), slab(right, 1, 2))
    if z_max - z_min >= 3:
        yield "staggered_tiles_with_overlap", (slab(left, 0, 2), slab(right, 1, 3))
    if z_max > z_min:
        yield "tiles_share_vertical_faces", (slab(left, 0, 1), slab(right, 0, 1))
        if width >= 2 and length >= 2:
            center_x, center_y = width // 2, length // 2
            yield (
                "corner_touch_with_gap",
                (
                    slab((0, 0, center_x, center_y), 0, 1),
                    slab((center_x, center_y, width, length), 0, 1),
                ),
            )


def _small_geometric_candidates(rows, statement, minimum, maximum, max_bytes):
    cap = _point_cap(rows, statement)
    if cap and cap <= 10**8:
        for name, points in _small_point_shapes(cap):
            if not minimum <= len(points) <= maximum or len(set(points)) != len(points):
                continue
            if any(abs(value) > cap for point in points for value in point):
                continue
            data = _pack_geometric_rows(
                (f"{x} {y}\n".encode() for x, y in points),
                len(points),
                b"",
                max_bytes,
            )
            yield name, data
        return
    footprint, _ = _aligned_footprint(rows, statement)
    vertical = _interval(VERTICAL_BOUNDS, statement)
    if footprint and vertical:
        _, width, length = rows[0]
        suffix = f" {width} {length}".encode()
        for name, blocks in _small_cuboid_shapes(width, length, *vertical):
            if minimum <= len(blocks) <= maximum:
                data = _pack_geometric_rows(
                    ((" ".join(map(str, block)) + "\n").encode() for block in blocks),
                    len(blocks),
                    suffix,
                    max_bytes,
                )
                yield name, data


def geometry_small_cases(grammar, samples, statement, *, max_bytes):
    """Yield compact edge cases for recognized geometric input layouts."""
    limits = _interval(COUNT_BOUNDS, statement)
    if not limits or not GEOMETRY.search(statement):
        return
    samples = tuple(islice(samples, 3))
    seen = {tuple(sample.split()) for sample in samples}
    for rows in _geometry_sample_rows(samples, max_bytes):
        for name, data in _small_geometric_candidates(
            rows, statement, *limits, max_bytes
        ):
            if not data:
                continue
            key = tuple(data.split())
            if key not in seen and (
                grammar is None or grammar.valid(data, expanded=True)
            ):
                seen.add(key)
                yield name, data
