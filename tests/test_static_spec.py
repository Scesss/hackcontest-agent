import pytest

from harness.static_spec import infer_array_grammar, valid_static_array_layout

SINGLE = r"""# Sort

### Формат ввода
Первая строка задаёт длину массива $N$ ($0 \leq N \leq 10^6$).
Вторая строка содержит $N$ целых чисел $a_i$ ($−10^8 \leq a_i \leq 10^8$).

### Формат вывода
Выведите отсортированный массив.
"""

COUNTED = r"""# Array value
Given an array of nonnegative integers.

## Input format
The first line contains an integer $t$, the number of test cases ($0 < t \le 10^4$).
For each test case:
* The first line contains $n$, the number of integers ($2 \le n \le 2 \cdot 10^5$);
* The next line contains $n$ numbers $a_{1}, a_2, \ldots, a_n$ ($0 \le a_i < 2^{18}$).
It is guaranteed that the sum of $n$ over all test cases is less than $2 \times 10^5$.

## Output format
Print the agreed value for each test case.
"""


def test_single_russian_latex_array_and_published_samples():
    assert infer_array_grammar(SINGLE, [{"input": "5\n1 5 2 4 3\n"}, b"0\n"]) == {
        "kind": "array",
        "size": [0, 1_000_000],
        "value": [-100_000_000, 100_000_000],
    }
    assert infer_array_grammar(SINGLE, [b"2\n1\n"]) is None
    assert infer_array_grammar(SINGLE, [b"2 1 3\n"]) is None


def test_static_layout_requires_rows_even_when_array_tokens_are_valid():
    assert valid_static_array_layout({"cases": [1, 3]}, b"2\n0\n\n2\n1 2\n")
    assert valid_static_array_layout({"cases": [1, 3]}, b"2\n2\n1 2\n0\n")
    assert not valid_static_array_layout({"cases": [1, 3]}, b"2\n0\n2\n1 2\n")
    assert not valid_static_array_layout({}, b"3\n1\n2 3\n")


def test_english_counted_arrays_strict_limits_and_explicit_total():
    assert infer_array_grammar(COUNTED, [b"2\n2\n0 262143\n3\n3 4 5\n"]) == {
        "kind": "array",
        "cases": [1, 10_000],
        "size": [2, 200_000],
        "value": [0, 262_143],
        "total_size": 199_999,
    }
    assert infer_array_grammar(COUNTED, [b"1\n2\n0 262144\n"]) is None
    assert (
        infer_array_grammar(
            COUNTED.replace(r"2 \times 10^5", "5"), [b"2\n2\n0 1\n3\n3 4 5\n"]
        )
        is None
    )
    assert (
        infer_array_grammar(
            COUNTED.split("It is guaranteed", maxsplit=1)[0] + "\n## Output\n", []
        )
        is None
    )


def test_plain_notation_descending_chains_and_wide_integer_powers():
    text = """## Input
The first line contains an integer n (8 ≥ n > 0).
The second line contains n integers (-2**63 <= a_i < 2^63).
## Output
Print the result.
"""
    assert infer_array_grammar(
        text, [b"2\n-9223372036854775808 9223372036854775807\n"]
    ) == {"kind": "array", "size": [1, 8], "value": [-(2**63), 2**63 - 1]}


@pytest.mark.parametrize(
    "text",
    [
        SINGLE.replace(
            "### Формат вывода",
            "Ни один элемент не может быть нулевым.\n### Формат вывода",
        ),
        SINGLE.replace("# Sort", "# Sort\nДан неубывающий массив."),
        SINGLE + "\nГарантируется, что существует ровно два различных элемента.",
        SINGLE.replace("длину массива $N$", "$N$ и $M$"),
        SINGLE.replace("$N$ целых чисел", "$N$ чисел"),
        SINGLE.replace("$N$ целых чисел", "$N$ неотрицательных целых чисел"),
        SINGLE.replace(r"10^6$)", r"N^6$)"),
        SINGLE.replace(r"10^6$)", r"10^{-6}$)"),
        SINGLE.replace(r"10^6$)", r"10^{99}$)"),
        SINGLE.replace(r"0 \leq N \leq 10^6", r"0 \leq N \geq 10^6"),
        SINGLE.replace(r"0 \leq N \leq 10^6", r"0 \leq N \leq 0^0"),
    ],
)
def test_unsupported_or_ambiguous_constraints_fail_closed(text):
    assert infer_array_grammar(text, []) is None
