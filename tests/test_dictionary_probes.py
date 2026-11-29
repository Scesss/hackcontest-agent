from harness.inputs import Grammar
from harness.string_probes import string_equality_cases

STATEMENT = "Для каждого сообщения подсчитайте вхождения строк словаря."


def test_dictionary_probes_cover_suffixes_overlaps_and_message_boundaries():
    grammar = Grammar(
        {
            "kind": "rows",
            "sections": [
                {
                    "fields": [
                        {"name": "n", "min": 1, "max": 2},
                        {"name": "q", "min": 1, "max": 3},
                    ]
                },
                {
                    "repeat": "$n",
                    "fields": [
                        {
                            "name": "word",
                            "type": "word",
                            "min": 1,
                            "max": 7,
                            "alphabet": "abc",
                        }
                    ],
                },
                {
                    "repeat": "$q",
                    "fields": [
                        {
                            "name": "message",
                            "type": "word",
                            "min": 1,
                            "max": 8,
                            "alphabet": "ab",
                        }
                    ],
                },
            ],
        }
    )
    results = dict(string_equality_cases(grammar, (), STATEMENT, max_bytes=40))
    assert all(grammar.valid(data) and len(data) <= 40 for data in results.values())
    _, short, long, message = results["dictionary_suffix_chain"].splitlines()
    assert long != short and long.endswith(short) and long in message
    _, pattern, message = results["dictionary_overlapping_matches"].splitlines()
    assert len(pattern) >= 2
    assert message.startswith(pattern) and message[1:].startswith(pattern)
    _, pattern, first, second = results["dictionary_message_boundary"].splitlines()
    assert all(pattern not in message for message in (first, second))
    assert pattern in first + second
    assert not list(
        string_equality_cases(grammar, (), "Выведите сумму чисел.", max_bytes=40)
    )
