from harness.inputs import Grammar
from harness.proposal_neighbors import proposal_neighbors


def test_mutations_cover_mixed_rows_without_changing_dimensions():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "q", "min": 1, "max": 4}]},
                {
                    "repeat": "$q",
                    "fields": [
                        {"name": "length", "min": 1, "max": 8},
                        {
                            "name": "s",
                            "type": "word",
                            "min": "$length",
                            "max": "$length",
                            "alphabet": "abcd",
                        },
                        {"name": "left", "min": 0, "max": 1000},
                        {"name": "right", "min": 0, "max": 1000},
                    ],
                },
            ],
        }
    )
    seed = b"2\n4  abcd  99 256\n4\tbcda 100 255\n"
    cases = list(proposal_neighbors(grammar, seed, max_bytes=100, limit=20))
    assert len(cases) == len({data for _, data in cases}) == 6
    assert all(grammar.valid(data) and data != seed for _, data in cases)
    assert all(data.startswith(b"2\n4  ") and b"\n4\t" in data for _, data in cases)
    by_label = dict(cases)
    assert by_label["word_prefix_and_number"].splitlines()[1] == b"4  abab  100 256"
    assert by_label["word_reverse_and_number"].splitlines()[1] == b"4  dcba  98 256"
    assert by_label["word_adjacent_key"].splitlines()[1] == b"4  bcda  99 256"
    assert by_label["numeric_pair"].splitlines()[1] == b"4  abcd  100 257"


def test_only_valid_sorted_distinct_array_neighbors_are_returned():
    grammar = Grammar(
        {
            "kind": "array",
            "size": [3, 3],
            "value": [0, 9],
            "sorted": True,
            "distinct": True,
        }
    )
    seed = b"3\n1 2 4\n"
    cases = list(proposal_neighbors(grammar, seed, max_bytes=len(seed), limit=2))
    assert len(cases) == 2
    assert all(grammar.valid(data) and data.startswith(b"3\n") for _, data in cases)
    assert list(proposal_neighbors(None, seed, max_bytes=100)) == []
    assert list(proposal_neighbors(grammar, seed, max_bytes=len(seed) - 1)) == []
    assert list(proposal_neighbors(grammar, b"3\n1 1 4\n", max_bytes=100)) == []


def test_word_only_neighbors_keep_length_and_use_only_explicit_alphabet():
    grammar = Grammar({"kind": "word", "size": [5, 5], "alphabet": "abc"})
    cases = dict(proposal_neighbors(grammar, b"abcba\n", max_bytes=16))
    assert cases["word_prefix"] == b"abcab\n"
    assert cases["word_repeated_letter"] == b"aaaaa\n"
    assert cases["word_adjacent_letters"] == b"aacba\n"
    assert all(grammar.valid(data) for data in cases.values())
