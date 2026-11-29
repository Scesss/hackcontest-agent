from harness.inputs import Grammar
from harness.probes import deterministic_cases, tool_applies, tool_cases
from harness.skills import select_skills
from harness.string_probes import string_equality_cases

PAIR_TASK = "Сравните две строки. Определите точное равенство строк."
WORD_TASK = "Для строки вычислите её наименьший период."
COUNTED_TASK = "Сравните строки в списке. Ключи могут повторяться."


def _word(name):
    return {"name": name, "type": "word", "min": 1, "max": 4096, "alphabet": "ab"}


def test_exact_string_skill_requires_textbook_string_context():
    assert any(
        card["id"] == "exact_string_equality"
        for card in select_skills(PAIR_TASK, "auto h = rolling_hash(input);")
    )
    for statement in (
        "Дан граф; выведите расстояние.",
        "Проверьте строку аутентификации криптографическим хешем.",
    ):
        assert all(
            card["id"] != "exact_string_equality"
            for card in select_skills(statement, "auto h = rolling_hash(input);")
        )


def test_pair_tool_yields_distinct_length_and_one_character_comparisons():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [_word("first")]},
                {"fields": [_word("second")]},
            ],
        }
    )
    assert tool_applies("string_equality", grammar, PAIR_TASK)
    cases = dict(
        tool_cases(grammar, "string_equality", statement=PAIR_TASK, max_bytes=100)
    )
    assert all(len(case) <= 100 and grammar.valid(case) for case in cases.values())
    first, second = cases["long_prefix_changed_tail"].splitlines()
    assert first[:-1] == second[:-1] and first[-1] != second[-1]
    shorter, longer = cases["proper_prefix_different_lengths"].splitlines()
    assert longer.startswith(shorter) and len(longer) == len(shorter) + 1
    control = cases["identical_long_strings"].splitlines()
    assert control[0] == control[1]


def test_counted_key_tools_preserve_permutation_and_allowed_repeats():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [{"name": "n", "min": 1, "max": 10}]},
                {"repeat": "$n", "fields": [_word("key")]},
            ],
        }
    )
    cases = dict(string_equality_cases(grammar, [], COUNTED_TASK, max_bytes=100))
    _, *original = cases["distinct_common_prefix_keys"].splitlines()
    _, *reordered = cases["reordered_common_prefix_keys"].splitlines()
    _, *repeated = cases["repeated_key_with_near_matches"].splitlines()
    assert original == reordered[::-1] and len(set(original)) == len(original)
    assert repeated[0] == repeated[-1]
    distinct = "Сравните строки. Дано несколько различных строк."
    assert "repeated_key_with_near_matches" not in dict(
        string_equality_cases(grammar, [], distinct, max_bytes=100)
    )


def test_word_tool_is_used_early_but_skips_unrelated_tasks():
    grammar = Grammar({"kind": "word", "size": [1, 4096], "alphabet": "ab"})
    assert not tool_applies("string_equality", grammar, "Слова только прочитайте")
    assert not list(
        tool_cases(
            grammar, "string_equality", statement="Check a cryptographic string hash"
        )
    )
    cases = dict(deterministic_cases(grammar, limit=6, statement=WORD_TASK))
    assert "long_prefix_changed_tail" in cases
    assert len(cases["long_prefix_changed_tail"].strip()) == 4096


def test_sample_word_changes_keep_typed_integers_and_word_length():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {"fields": [_word("text")]},
                {"fields": [{"name": "query", "min": 1, "max": 5}]},
            ],
        }
    )
    cases = dict(
        string_equality_cases(grammar, [b"ababa\n3\n"], WORD_TASK, max_bytes=100)
    )
    assert cases == {
        "sample_changed_last_character": b"ababb\n3\n",
        "sample_changed_first_character": b"bbaba\n3\n",
    }
