from harness.inputs import Grammar
from harness.recurrence_probes import fibonacci_cases


def test_fibonacci_probes_keep_the_digit_and_byte_bounds():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "q", "min": 1, "max": 100}]},
                {
                    "repeat": "$q",
                    "fields": [
                        {
                            "name": "x",
                            "type": "word",
                            "min": 1,
                            "max": 3,
                            "alphabet": "0123456789",
                        }
                    ],
                },
            ],
        }
    )
    cases = dict(
        fibonacci_cases(grammar, "Fibonacci membership queries", max_bytes=100)
    )
    assert cases
    for data in cases.values():
        assert len(data) <= 100
        assert grammar.valid(data, expanded=True)
    assert 987 in map(int, cases["fibonacci_digit_limit"].splitlines()[1:])
    assert 988 in map(int, cases["fibonacci_digit_limit"].splitlines()[1:])
    assert not list(fibonacci_cases(grammar, "Prime queries", max_bytes=100))
