import pytest

from harness.baseline import boundary_input
from harness.inputs import INPUT_BYTES, Grammar


@pytest.mark.parametrize(
    ("kind", "token"),
    [("maximum", b"1000000000"), ("prime", b"999999937"), ("square", b"999950884")],
)
def test_large_array_keeps_maximum_count_for_each_strategy(kind, token):
    grammar = Grammar({"kind": "array", "size": [1, 200_000], "value": [1, 10**9]})
    data = boundary_input(grammar, kind)
    assert data == b"200000\n" + (token + b" ") * 199_999 + token + b"\n"
    assert len(data) > INPUT_BYTES
    assert not grammar.valid(data)
    assert grammar.valid(data, expanded=True)


def test_numeric_rows_hold_structural_counts_at_maximum():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "n", "min": 1, "max": 600}]},
                {
                    "repeat": "$n",
                    "fields": [{"name": "a", "min": 1, "max": "$n"}],
                },
                {"fields": [{"name": "b", "min": 1, "max": 25, "count": "$n"}]},
            ],
        }
    )
    data = boundary_input(grammar, "square")
    assert data == b"600\n" + b"576\n" * 600 + b"16 " * 599 + b"16\n"
    assert not grammar.valid(data)
    assert grammar.valid(data, expanded=True)


def test_boundary_respects_distinctness_and_total_size():
    grammar = Grammar(
        {
            "kind": "array",
            "size": [2, 5],
            "value": [4, 8],
            "distinct": True,
            "sorted": True,
            "cases": [2, 5],
            "total_size": 8,
        }
    )
    data = boundary_input(grammar, "maximum")
    assert data == b"2\n5\n4 5 6 7 8\n3\n6 7 8\n"
    assert grammar.valid(data, expanded=True)


def test_prime_is_strictly_below_boundary():
    assert (
        boundary_input(Grammar({"kind": "integer", "value": [1, 17]}), "prime")
        == b"13\n"
    )


def test_maximum_over_the_local_byte_budget_is_never_truncated():
    grammar = Grammar({"kind": "array", "size": [1, 10**20], "value": [1, 10**9]})
    with pytest.raises(ValueError, match="4 MiB"):
        boundary_input(grammar, "maximum")
