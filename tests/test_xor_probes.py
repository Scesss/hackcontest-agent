import pytest

from harness.inputs import Grammar
from harness.xor_probes import xor_prefix_cases


def test_xor_prefix_tools_preserve_the_singleton_complement_property():
    grammar = Grammar({"kind": "array", "size": [2, 100], "value": [0, 1023]})
    cases = dict(xor_prefix_cases(grammar, "Find the maximum XOR.", max_bytes=2500))
    assert tuple(cases) == (
        "xor_complementary_prefixes",
        "xor_distinct_prefix_pivots",
        "xor_masked_trie",
    )
    for index, name in enumerate(tuple(cases)[:2]):
        data = cases[name]
        assert grammar.valid(data, expanded=True)
        count, *values = map(int, data.split())
        assert count == len(values) == 100
        mask = 1023 if index == 0 else 1008
        assert any(value & mask == mask for value in values)
        for start in range(count):
            value = values[start]
            for end in range(start + 1, count):
                value ^= values[end]
                assert value & mask != mask
    maxima = [value for value in values if value & 1008 == 1008]
    assert len(maxima) > 1
    assert maxima == sorted(set(maxima))


@pytest.mark.parametrize(
    ("statement", "value", "extra"),
    [
        ("Find the sum", [0, 1023], {}),
        ("Find XOR", [-5, 1023], {}),
        ("Find XOR", [0, 1023], {"distinct": True}),
        ("Find XOR", [0, 1023], {"sorted": True}),
    ],
)
def test_xor_prefix_tools_skip_unsupported_constraints(statement, value, extra):
    grammar = Grammar({"kind": "array", "size": [2, 10], "value": value, **extra})
    assert not list(xor_prefix_cases(grammar, statement, max_bytes=1000))


def test_xor_prefix_tools_respect_case_count_total_size_and_byte_limit():
    grammar = Grammar(
        {
            "kind": "array",
            "size": [2, 30],
            "value": [0, 1023],
            "cases": [3, 5],
            "total_size": 17,
        }
    )
    cases = list(xor_prefix_cases(grammar, "Примените исключающее ИЛИ.", max_bytes=60))
    assert cases
    for _, data in cases:
        assert len(data) <= 60
        assert data.splitlines()[0] == b"3"
        assert grammar.valid(data, expanded=True)


def test_xor_masked_trie_keeps_a_smaller_exact_answer():
    grammar = Grammar({"kind": "array", "size": [2, 80], "value": [0, 255]})
    cases = dict(xor_prefix_cases(grammar, "Find XOR", max_bytes=1000))
    data = cases["xor_masked_trie"]
    assert grammar.valid(data, expanded=True)
    count, *values = map(int, data.split())
    assert count == len(values) == 80
    assert values[0] == 128 | 5
    assert values[count // 2 - 1] == 128 | 3
    best = 0
    for start in range(count):
        xor = maximum = values[start]
        for end in range(start + 1, count):
            xor ^= values[end]
            maximum = max(maximum, values[end])
            best = max(best, maximum & xor)
    assert best == 128 | 2


def test_long_xor_requires_both_endpoints():
    grammar = Grammar({"kind": "array", "size": [2, 1000], "value": [0, 1023]})
    cases = dict(xor_prefix_cases(grammar, "Find XOR", max_bytes=7000))
    count, *values = map(int, cases["xor_long_cancellation"].split())
    assert count == 1000
    assert values[:2] == [1023, 1]
    assert values[2:-1] == [0] * 997
    assert values[-1] == 1


def test_fixed_signed_priority_probe():
    from harness.xor_probes import _mt_priorities, seeded_xor_cases, source_seed

    assert [x % (1 << 32) for x in _mt_priorities(5489, 4)] == [
        3499211612,
        581869302,
        3890346734,
        3586334585,
    ]
    source = "std::mt19937 rng(777); const int priority = (int) rng();"
    assert source_seed(source) == 777
    assert source_seed("std::mt19937 rng(777); double x = rng();") is None
    grammar = Grammar({"kind": "array", "size": [2, 1000], "value": [0, 4095]})
    ((name, data),) = seeded_xor_cases(grammar, "Find XOR", 777, max_bytes=8000)
    assert name == "xor_seeded_ties"
    assert grammar.valid(data, expanded=True)
    _, *values = map(int, data.split())
    markers = [(i, value) for i, value in enumerate(values) if value >= 4080]
    assert len(markers) > 10
    priorities = list(_mt_priorities(777, len(values)))
    assert [(value, priorities[i]) for i, value in markers] == sorted(
        (value, priorities[i]) for i, value in markers
    )
