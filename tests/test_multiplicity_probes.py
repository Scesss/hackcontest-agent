from collections import Counter
from math import prod

from harness.inputs import Grammar
from harness.multiplicity_probes import multiplicity_applies, multiplicity_cases

STATEMENT = (
    "Given two integer arrays, count ways to choose a strictly increasing common "
    "subsequence of maximum length with exactly k odd values, modulo 1_000_000_007."
)


def grammar(*, quota=True):
    return Grammar(
        {
            "kind": "rows",
            "sections": [
                {
                    "fields": [
                        *([{"name": "k", "min": 0, "max": 20}] if quota else []),
                        {"name": "m", "min": 1, "max": 110},
                        {"name": "n", "min": 1, "max": 120},
                    ]
                },
                {"fields": [{"name": "a", "count": "$n", "min": -20, "max": 30}]},
                {"fields": [{"name": "b", "count": "$m", "min": -30, "max": 20}]},
            ],
        }
    )


def test_repeated_layers_create_feasible_counts_beyond_machine_integer_range():
    spec = grammar()
    assert multiplicity_applies(spec, STATEMENT)
    cases = dict(multiplicity_cases(spec, STATEMENT, max_bytes=1000))
    assert set(cases) == {
        "multiplicity_balanced",
        "multiplicity_asymmetric",
        "multiplicity_single_parity",
        "multiplicity_compact",
    }
    for data in cases.values():
        assert spec.valid(data)
        header, first, second = (
            list(map(int, line.split())) for line in data.splitlines()
        )
        k, m, n = header
        assert len(first) == n and len(second) == m
        assert first == sorted(first) and second == sorted(second)
        assert set(first) == set(second)
        assert k <= sum(value % 2 for value in set(first))
    _, first, second = cases["multiplicity_balanced"].splitlines()
    left, right = Counter(first.split()), Counter(second.split())
    assert prod(left[value] * right[value] for value in left) == 2**72
    assert b"-1" in left and b"1" in left


def test_gate_and_bound_without_optional_quota():
    spec = grammar(quota=False)
    assert multiplicity_applies(spec, STATEMENT)
    assert list(multiplicity_cases(spec, STATEMENT, max_bytes=12)) == []
    assert list(multiplicity_cases(spec, STATEMENT, max_bytes=1000))
    assert not multiplicity_applies(spec, STATEMENT.replace("strictly", "weakly"))
    assert not multiplicity_applies(spec, STATEMENT.replace("modulo", "using"))
    assert not multiplicity_applies(spec, STATEMENT + " All elements are distinct.")
    assert not multiplicity_applies(grammar(), STATEMENT.replace("odd", "prime"))
