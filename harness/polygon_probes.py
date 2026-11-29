"""Build small point-in-polygon cases for a known vertex-list input layout."""

import re

_POLYGON = re.compile(r"\b(?:polygons?|многоугольник\w*)\b", re.IGNORECASE)
_MEMBERSHIP = re.compile(
    r"\b(?:inside|contains?|within|containment|внутри|принадлеж\w*)\b",
    re.IGNORECASE,
)
_POINT = re.compile(r"\b(?:points?|точк\w*)\b", re.IGNORECASE)
_DIRECTIONS = re.compile(
    r"\b(?:counter[- ]?clockwise|clockwise|(?:против|по)\s+часовой\s+стрелке)\b",
    re.IGNORECASE,
)
_CONVEX = re.compile(r"\b(?:convex|выпукл\w*)\b", re.IGNORECASE)
_OPTIONAL_CONVEX = re.compile(
    r"\b(?:not necessarily convex|не обязательно выпукл\w*)\b", re.IGNORECASE
)
_NO_BOUNDARY = re.compile(
    r"\b(?:point[^.\n]{0,45}(?:never|not)[^.\n]{0,35}(?:boundary|edges?|sides?)"
    r"|точк\w*[^.\n]{0,45}\bне\s+(?:леж\w*|принадлеж\w*|наход\w*)"
    r"[^.\n]{0,30}(?:границ\w*|р[её]бер\w*|р[её]бр\w*|сторон\w*))\b",
    re.IGNORECASE,
)

_RECTANGLE = ((0, 0), (4, 0), (4, 3), (0, 3))
_DIAMOND = ((0, 2), (2, 0), (4, 2), (2, 4))
_TRIANGLE = ((0, 0), (4, 1), (1, 4))
_NOTCH = ((0, 0), (6, 0), (6, 2), (2, 2), (2, 6), (0, 6))
_U_SHAPE = ((0, 0), (6, 0), (6, 6), (4, 6), (4, 2), (2, 2), (2, 6), (0, 6))

_SHAPES = (
    ("polygon_ray_through_vertex", _TRIANGLE, (1, 1)),
    ("polygon_boundary_horizontal", _RECTANGLE, (2, 0)),
    ("polygon_ray_touches_vertex", _DIAMOND, (-1, 0)),
    ("polygon_concave_exterior", _NOTCH, (4, 4)),
    ("polygon_diagonal_bbox_exterior", _DIAMOND, (0, 0)),
    ("polygon_low_boundary_vertex", _DIAMOND, (2, 0)),
    ("polygon_concave_notch", _U_SHAPE, (3, 4)),
    ("polygon_boundary_vertex", _RECTANGLE, (0, 0)),
    ("polygon_interior", _RECTANGLE, (2, 1)),
    ("polygon_ray_through_two_vertices", _DIAMOND, (-1, 2)),
    ("polygon_boundary_vertical", _RECTANGLE, (0, 1)),
    ("polygon_horizontal_line_exterior", _RECTANGLE, (5, 0)),
    ("polygon_concave_interior", _NOTCH, (1, 4)),
    ("polygon_concave_boundary", _NOTCH, (2, 4)),
)


def _layout(grammar, samples, statement):
    spec = grammar.spec
    if (
        spec["kind"] != "rows"
        or len(spec["sections"]) != 2
        or not all(regex.search(statement) for regex in (_POLYGON, _MEMBERSHIP, _POINT))
    ):
        return None
    header, rows = spec["sections"]
    fields = header["fields"]
    vertices = rows["fields"]
    if (
        header.get("repeat", 1) != 1
        or len(fields) != 3
        or len(vertices) != 2
        or rows.get("repeat") != "$" + fields[0]["name"]
        or not all(
            field.get("type", "int") == "int"
            and field.get("count", 1) == 1
            and type(field["min"]) is int
            and type(field["max"]) is int
            for field in fields + vertices
        )
        or (samples and not any(grammar.valid(case, expanded=True) for case in samples))
    ):
        return None
    bounds = [
        (max(query["min"], vertex["min"]), min(query["max"], vertex["max"]))
        for query, vertex in zip(fields[1:], vertices)
    ]
    return fields[0], bounds


def _shift(vertices, point, bounds):
    coordinates = (*vertices, point)
    offsets = []
    for axis, (lower, upper) in enumerate(bounds):
        start = lower - min(p[axis] for p in coordinates)
        end = upper - max(p[axis] for p in coordinates)
        if start > end:
            return None
        offsets.append(min(end, max(start, 0)))
    dx, dy = offsets
    return [(x + dx, y + dy) for x, y in coordinates]


def polygon_cases(grammar, samples, statement, *, max_bytes):
    """Yield small, simple polygons and query points under the declared bounds."""
    layout = _layout(grammar, samples, statement)
    if layout is None:
        return
    count, bounds = layout
    directions = {
        -1 if match.lower().startswith(("counter", "против")) else 1
        for match in _DIRECTIONS.findall(statement)
    }
    convex_only = _CONVEX.search(statement) and not _OPTIONAL_CONVEX.search(statement)
    boundary_forbidden = _NO_BOUNDARY.search(statement)
    shapes = list(_SHAPES)
    if len(directions) != 1:
        shapes.insert(
            1,
            (
                "polygon_reversed_orientation",
                tuple(reversed(_RECTANGLE)),
                (2, 1),
            ),
        )
    seen = set()
    for name, vertices, point in shapes:
        if (
            not count["min"] <= len(vertices) <= count["max"]
            or (convex_only and "concave" in name)
            or (boundary_forbidden and "boundary" in name)
        ):
            continue
        if directions == {1}:
            vertices = tuple(reversed(vertices))
        coordinates = _shift(vertices, point, bounds)
        if coordinates is None:
            continue
        *vertices, (x, y) = coordinates
        data = (
            f"{len(vertices)} {x} {y}\n"
            + "".join(f"{px} {py}\n" for px, py in vertices)
        ).encode()
        if len(data) <= max_bytes and data not in seen and grammar.valid(data):
            seen.add(data)
            yield name, data
