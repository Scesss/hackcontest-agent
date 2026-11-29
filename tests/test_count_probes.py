from harness.count_probes import counted_cases
from harness.inputs import Grammar


def test_counted_words_are_maximal_distinct_and_keep_trailing_queries():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "n", "min": 1, "max": 1000}]},
                {
                    "repeat": "$n",
                    "fields": [
                        {
                            "name": "name",
                            "type": "word",
                            "min": 1,
                            "max": 2000,
                            "alphabet": "abc",
                        }
                    ],
                },
                {"fields": [{"name": "query", "min": 1, "max": "$n"}]},
            ],
        }
    )
    ((name, data),) = list(
        counted_cases(grammar, [b"2\na\nb\n2\n"], "Names", max_bytes=3_000_000)
    )
    assert name == "max_common_prefix_words"
    header, *words, query = data.splitlines()
    assert header == b"1000" and query == b"2"
    assert len(set(words)) == 1000
    assert all(len(word) == 2000 and word.startswith(b"c" * 1993) for word in words)


def test_counted_decimal_words_respect_file_limit_and_no_leading_zero():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "n", "min": 1, "max": 1000000}]},
                {
                    "repeat": "$n",
                    "fields": [
                        {
                            "name": "num",
                            "type": "word",
                            "min": 1,
                            "max": 5000,
                            "alphabet": "0123456789",
                        }
                    ],
                },
            ],
        }
    )
    cases = dict(
        counted_cases(
            grammar,
            [b"2\n1\n8\n"],
            "Размер входа не превышает 1 Мб.",
            max_bytes=4_000_000,
        )
    )
    data = cases["max_common_prefix_words"]
    count, *words = data.splitlines()
    assert count == b"199"
    assert len(data) <= 1_000_000
    assert all(len(word) == 5000 and not word.startswith(b"0") for word in words)
    shortest, *queries = cases["max_decimal_queries"].splitlines()
    assert shortest == b"499996"
    assert len(queries) == 499996 and set(queries) == {b"1"}
    assert len(cases["max_decimal_queries"]) == 999999
    count, *long_words = cases["max_decimal_digits"].splitlines()
    assert count == b"199" and set(long_words) == {b"9" * 5000}

    official = dict(
        counted_cases(
            grammar,
            [b"1\n1\n"],
            "Размер входа не превышает 1 Мб.",
            max_bytes=1024**2,
        )
    )
    assert official["max_decimal_queries"].startswith(b"524284\n")
    assert len(official["max_decimal_queries"]) == 1_048_575


def test_numeric_word_len_counts_header_and_minimum_rows():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "n", "min": 2, "max": 9}]},
                {
                    "repeat": "$n",
                    "fields": [
                        {
                            "name": "query",
                            "type": "word",
                            "min": 1,
                            "max": 20,
                            "alphabet": "19",
                        }
                    ],
                },
            ],
        }
    )
    cases = dict(counted_cases(grammar, [b"2\n1\n9\n"], "", max_bytes=15))
    assert cases["max_decimal_queries"] == b"6\n1\n1\n1\n1\n1\n1\n"
    assert cases["max_decimal_digits"] == b"2\n99999\n99999\n"


def test_paths_respect_declared_limits_and_parallel_edge_permission():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {
                    "fields": [
                        {"name": "n", "min": 2, "max": 700},
                        {"name": "m", "min": 1, "max": 980},
                    ]
                },
                {
                    "repeat": "$m",
                    "fields": [
                        {"name": "from", "min": 1, "max": "$n"},
                        {"name": "to", "min": 1, "max": "$n"},
                    ],
                },
                {
                    "fields": [
                        {"name": "s", "min": 1, "max": "$n"},
                        {"name": "t", "min": 1, "max": "$n"},
                    ]
                },
            ],
        }
    )
    simple = dict(counted_cases(grammar, [], "Дан связный граф.", max_bytes=10000))
    assert set(simple) == {"max_simple_path"}
    first, *edges, last = simple["max_simple_path"].splitlines()
    assert first == b"700 699" and len(edges) == 699 and last == b"1 700"
    assert len(set(edges)) == 699
    graph = dict(
        counted_cases(
            grammar, [], "Дан граф, он может содержать кратные рёбра.", max_bytes=10000
        )
    )
    first, *edges, last = graph["parallel_shortest_path"].splitlines()
    assert first == b"65 128" and len(edges) == 128 and last == b"1 65"
    assert edges[::2] == edges[1::2]
