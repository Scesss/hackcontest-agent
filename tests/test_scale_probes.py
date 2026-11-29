from itertools import pairwise

from harness.inputs import Grammar
from harness.scale_probes import scale_cases


def test_box_dimensions_and_both_corners_scale_together():
    statement = r"""
    Даны блоки с координатами противоположных углов $(x_1, y_1, z_1)$
    и $(x_2, y_2, z_2)$. Пределы размеров $1 \le W, L \le 10^4$.
    """
    sample = b"1 10 10\n0 0 0 10 10 10\n"
    name, data = next(scale_cases(None, [sample], statement, max_bytes=1000))
    assert name == "scaled_coordinates"
    assert data == b"1 10000 10000\n0 0 0 10000 10000 10\n"
    assert b"1 20 20\n0 0 0 20 20 10\n" in {
        case for _, case in scale_cases(None, [sample], statement, max_bytes=1000)
    }
    assert not list(scale_cases(None, [sample], statement, max_bytes=10))


def test_absolute_point_bound_sets_scale_without_changing_count_or_signs():
    statement = r"""
    Первая строка содержит число точек. Далее — координаты точек.
    Координаты не превышают $10^3$ по модулю.
    """
    sample = b"3\n-20 2\n5 -7\n6 0\n"
    _, data = next(scale_cases(None, [sample], statement, max_bytes=1000))
    assert data == b"3\n-1000 100\n250 -350\n300 0\n"


def test_typed_coordinate_bounds_preserve_other_fields_and_count():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {
                    "fields": [
                        {"name": "n", "min": 1, "max": 8},
                        {"name": "width", "min": 1, "max": 90},
                    ]
                },
                {
                    "repeat": "$n",
                    "fields": [
                        {"name": "id", "min": 1, "max": "$n"},
                        {"name": "x", "min": 0, "max": "$width"},
                        {"name": "y", "min": -150, "max": 170},
                    ],
                },
            ],
        }
    )
    sample = b"2 10\n1 3 -10\n2 9 3\n"
    _, data = next(scale_cases(grammar, [sample], "Даны координаты.", max_bytes=1000))
    assert data == b"2 90\n1 27 -90\n2 81 27\n"
    assert grammar.valid(data, expanded=True)


def test_no_coordinate_mutation_for_non_geometry_or_ambiguous_layout():
    assert not list(
        scale_cases(None, [b"1 2 3 4\n"], "Add four numbers.", max_bytes=1000)
    )
    assert not list(
        scale_cases(None, [b"2\n1 3 9 7\n2 9 10 12\n"], "Coordinates.", max_bytes=1000)
    )


def test_zero_or_malformed_footprint_cannot_cause_division_error():
    statement = r"Coordinates (x_1,y_1,z_1) and (x_2,y_2,z_2), W,L\le 100"
    assert not list(scale_cases(None, [b"0 0 0\n"], statement, max_bytes=100))


def test_geometry_max_uses_exact_count_and_distinct_bounded_grid():
    from harness.scale_probes import geometry_max_cases

    statement = r"""
    Дано N различных точек, $3 \le N \leq 12$.
    Координаты не превышают $10^2$ по модулю.
    """
    sample = b"3\n0 0\n0 1\n1 0\n"
    ((name, data),) = list(
        geometry_max_cases(None, [sample], statement, max_bytes=1024)
    )
    assert name == "max_distinct_point_grid"
    count, *points = data.splitlines()
    assert count == b"12" and len(set(points)) == 12
    assert all(abs(int(x)) <= 100 for x in b" ".join(points).split())
    assert not list(
        geometry_max_cases(
            None, [sample], statement.replace("по модулю", ""), max_bytes=1024
        )
    )


def test_geometry_max_cuboids_have_disjoint_ordered_vertical_intervals():
    from harness.scale_probes import geometry_max_cases

    statement = r"""
    Дано N блоков, $1 \le N \leq 100$, координаты противоположных углов
    $(x_1, y_1, z_1)$ и $(x_2, y_2, z_2)$.
    Ограничения $0 \le z_1 < z_2 \le 10^3$.
    """
    sample = b"2 10 10\n0 0 0 10 5 5\n0 5 5 10 10 10\n"
    ((name, data),) = list(geometry_max_cases(None, [sample], statement, max_bytes=150))
    assert name == "max_disjoint_cuboid_stack" and len(data) <= 150
    header, *blocks = data.splitlines()
    n, width, length = map(int, header.split())
    assert n == len(blocks) and (width, length) == (10, 10)
    coords = [list(map(int, row.split())) for row in blocks]
    assert all(
        x == 0 and y == 0 and a == width and b == length and 0 <= z < top <= 1000
        for x, y, z, a, b, top in coords
    )
    assert all(left[2] > right[-1] for left, right in pairwise(coords))


def test_geometry_small_exercises_collinearity_spacing_and_label_order():
    from harness.scale_probes import geometry_small_cases

    statement = r"""
    Дано N различных точек, $3 \le N \leq 10$. Координаты не превышают 100 по модулю.
    """
    sample = b"3\n0 0\n1 0\n2 0\n"
    cases = list(geometry_small_cases(None, [sample], statement, max_bytes=1024))
    assert {
        "wide_right_triangle",
        "collinear_unequal_gaps",
        "isosceles_apex_first",
    } <= {name for name, _ in cases}
    assert all(data.split() != sample.split() for _, data in cases)
    for _, data in cases:
        n, *points = data.splitlines()
        assert 3 <= int(n) <= 10 and int(n) == len(set(points))
        assert all(
            -100 <= int(token) <= 100 for point in points for token in point.split()
        )


def test_geometry_small_cuboids_cover_ties_without_overlap():
    from itertools import combinations

    from harness.scale_probes import geometry_small_cases

    statement = r"""
    Дано N блоков, $1 \le N \leq 100$, координаты противоположных углов
    $(x_1, y_1, z_1)$ и $(x_2, y_2, z_2)$.
    Ограничения $0 \le z_1 < z_2 \le 10^3$.
    """
    sample = b"1 10 10\n0 0 0 10 10 10\n"
    cases = dict(geometry_small_cases(None, [sample], statement, max_bytes=1024))
    assert {
        "smaller_cover_at_later_height",
        "cover_after_old_events",
        "touching_layers_without_overlap",
        "tiles_share_vertical_faces",
        "corner_touch_with_gap",
    } <= cases.keys()
    for data in cases.values():
        first, *blocks = data.splitlines()
        n, w, l = map(int, first.split())
        assert n == len(blocks) and (w, l) == (10, 10)
        coords = [list(map(int, row.split())) for row in blocks]
        assert all(all(row[i] < row[i + 3] for i in range(3)) for row in coords)
        assert not any(
            all(max(a[i], b[i]) < min(a[i + 3], b[i + 3]) for i in range(3))
            for a, b in combinations(coords, 2)
        )
