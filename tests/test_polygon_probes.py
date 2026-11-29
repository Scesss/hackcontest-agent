from itertools import pairwise

from harness.inputs import Grammar
from harness.polygon_probes import polygon_cases


def _grammar(low=-10, high=10):
    def field(name, minimum, maximum):
        return {"name": name, "min": minimum, "max": maximum}

    return Grammar(
        {
            "kind": "rows",
            "sections": [
                {
                    "fields": [
                        field("n", 3, 100),
                        field("x", low, high),
                        field("y", low, high),
                    ]
                },
                {
                    "repeat": "$n",
                    "fields": [field("px", low, high), field("py", low, high)],
                },
            ],
        }
    )


def _geometry(data):
    header, *vertices = [list(map(int, row.split())) for row in data.splitlines()]
    n, x, y = header
    assert n == len(vertices)
    parity = False
    area = 0
    boundary = False
    for (ax, ay), (bx, by) in pairwise([*vertices, vertices[0]]):
        area += ax * by - ay * bx
        cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
        boundary |= (
            cross == 0
            and min(ax, bx) <= x <= max(ax, bx)
            and min(ay, by) <= y <= max(ay, by)
        )
        if (ay > y) != (by > y):
            parity ^= (cross > 0) == (by > ay)
    return "boundary" if boundary else "inside" if parity else "outside", area


def test_polygon_cases_cover_vertices_edges_concavity_and_both_orders():
    grammar = _grammar()
    cases = dict(
        polygon_cases(grammar, [], "Is the point inside the polygon?", max_bytes=100)
    )
    assert all(grammar.valid(data) for data in cases.values())
    expected = {
        "polygon_ray_through_vertex": "inside",
        "polygon_boundary_horizontal": "boundary",
        "polygon_ray_touches_vertex": "outside",
        "polygon_concave_exterior": "outside",
        "polygon_diagonal_bbox_exterior": "outside",
        "polygon_low_boundary_vertex": "boundary",
        "polygon_concave_notch": "outside",
        "polygon_boundary_vertex": "boundary",
        "polygon_interior": "inside",
        "polygon_ray_through_two_vertices": "outside",
        "polygon_boundary_vertical": "boundary",
        "polygon_horizontal_line_exterior": "outside",
        "polygon_concave_interior": "inside",
        "polygon_concave_boundary": "boundary",
        "polygon_reversed_orientation": "inside",
    }
    assert {name: _geometry(case)[0] for name, case in cases.items()} == expected
    assert _geometry(cases["polygon_interior"])[1] > 0
    assert _geometry(cases["polygon_reversed_orientation"])[1] < 0


def test_polygon_cases_honor_positive_bounds_and_stricter_statement():
    grammar = _grammar(10, 16)
    cases = dict(
        polygon_cases(
            grammar,
            [],
            "Is the point inside this convex polygon? Vertices are clockwise. "
            "The point is never on the boundary.",
            max_bytes=100,
        )
    )
    assert cases
    for name, data in cases.items():
        assert "concave" not in name
        assert "boundary" not in name
        assert "reversed" not in name
        assert grammar.valid(data)
        assert _geometry(data)[1] < 0


def test_polygon_cases_skip_unrelated_formats_and_respect_byte_limit():
    grammar = _grammar()
    assert not list(
        polygon_cases(grammar, [], "Calculate polygon area.", max_bytes=100)
    )
    assert not list(
        polygon_cases(grammar, [], "Is the point inside the polygon?", max_bytes=9)
    )
    arrays = Grammar({"kind": "array", "size": [1, 10], "value": [0, 100]})
    assert not list(
        polygon_cases(arrays, [], "Is the point inside the polygon?", max_bytes=100)
    )
