"""Small exact-equality examples for textbook string and border algorithms."""

import re
from itertools import chain, islice

from .dictionary_probes import dictionary_cases, dictionary_pattern_context
from .rows import bound

STRING_CONTEXT = re.compile(
    r"\b(?:строк\w*|подстрок\w*|слов[ао]\w*|палиндром\w*|"
    r"strings?|substrings?|palindromes?|word lists?)\b",
    re.IGNORECASE,
)
EQUALITY_CONTEXT = re.compile(
    r"х[еэ]ш\w*|равенств|сравн\w*|совпад\w*|одинаков\w*|повтор\w*|период\w*|префикс\w*|границ\w*|палиндром\w*|"
    r"\b(?:rolling hash|hashing|equal\w*|compar\w*|matching|border\w*|period\w*|palindrom\w*)\b",
    re.IGNORECASE,
)
SECURITY_CONTEXT = re.compile(
    r"криптограф|аутентификац|\b(?:cryptographic|authentication|credentials)\b",
    re.IGNORECASE,
)
DISTINCT_CONTEXT = re.compile(
    r"(?:строк\w*|слов\w*|keys?|words?|strings?)[^.!?;\n]{0,45}?"
    r"(?:различн\w*|уникальн\w*|distinct|unique)|"
    r"(?:различн\w*|уникальн\w*|distinct|unique)\s+(?:строк\w*|слов\w*|keys?|words?|strings?)",
    re.IGNORECASE,
)
REPEATED_CONTEXT = re.compile(
    r"могут\s+(?:повторяться|совпадать)|повторени\w*\s+разреш\w*|"
    r"duplicates?\s+(?:are\s+)?allowed|(?:may|can)\s+repeat|multiset|мультимножеств",
    re.IGNORECASE,
)
MAX_WORD = 4096


def textbook_strings(statement):
    return STRING_CONTEXT.search(statement) is not None and not SECURITY_CONTEXT.search(
        statement
    )


def string_probes_apply(statement):
    return not SECURITY_CONTEXT.search(statement) and (
        dictionary_pattern_context(statement)
        or (
            STRING_CONTEXT.search(statement) is not None
            and EQUALITY_CONTEXT.search(statement) is not None
        )
    )


def _shapes(size, letters):
    a, b = letters[:2]
    alternating = ((a + b) * ((size + 1) // 2))[:size]
    middle = size // 2
    uniform = a * size
    return (
        ("long_prefix_changed_tail", uniform[:-1] + b),
        ("long_suffix_changed_head", b + uniform[1:]),
        ("overlapping_border", alternating),
        (
            "broken_border",
            alternating[:middle]
            + (b if alternating[middle] == a else a)
            + alternating[middle + 1 :],
        ),
        (
            "mirrored_border",
            alternating[:middle] + a * (size % 2) + alternating[:middle][::-1],
        ),
    )


def _word_cases(spec, statement, max_bytes):
    low, high = spec["size"]
    count_min, count_max = spec.get("cases", (1, 1))
    if count_min > 16:
        return
    count = min(count_max, max(count_min, 4))
    header = f"{count}\n" if "cases" in spec else ""
    budget = min(
        spec.get("total_size", max_bytes),
        max_bytes - len(header) - count,
    )
    size = min(high, budget // count, MAX_WORD)
    letters = tuple(dict.fromkeys(spec["alphabet"]))
    if size < max(2, low) or len(letters) < 2:
        return
    base = letters[0] * size
    shapes = _shapes(size, letters)
    distinct = DISTINCT_CONTEXT.search(statement) is not None
    for name, shape in shapes:
        if distinct:
            words = list(dict.fromkeys((shape, base, *(word for _, word in shapes))))
            if len(words) < count:
                continue
        else:
            words = (shape, base) * ((count + 1) // 2)
        yield name, (header + "\n".join(words[:count]) + "\n").encode()


def _fixed_word_fields(section, count):
    fields = section["fields"]
    if len(fields) != count or any(
        field.get("type") != "word"
        or field.get("count", 1) != 1
        or type(field["min"]) is not int
        or type(field["max"]) is not int
        for field in fields
    ):
        return None
    return fields


def _pair_cases(sections, max_bytes, statement):
    if any(section.get("repeat", 1) != 1 for section in sections):
        return
    separate = len(sections) == 2
    if separate:
        one, two = (_fixed_word_fields(section, 1) for section in sections)
        fields = one + two if one and two else None
    elif len(sections) == 1:
        fields = _fixed_word_fields(sections[0], 2)
    else:
        return
    if not fields:
        return
    low = max(2, *(field["min"] for field in fields))
    size = min(MAX_WORD, (max_bytes - 2) // 2, *(field["max"] for field in fields))
    shared = set(fields[0]["alphabet"]) & set(fields[1]["alphabet"])
    letters = sorted(shared)
    if (
        size < low
        or len(letters) < 2
        or not all(letter.isascii() for letter in letters)
    ):
        return
    base = letters[0] * size
    separator = "\n" if separate else " "

    def payload(a, b):
        return (a + separator + b + "\n").encode()

    if not DISTINCT_CONTEXT.search(statement):
        yield "identical_long_strings", payload(base, base)
    for name, shape in _shapes(size, letters):
        if shape == base:
            continue
        yield name, payload(base, shape)
        if shape != base and name in {
            "long_prefix_changed_tail",
            "long_suffix_changed_head",
        }:
            yield name + "_reversed", payload(shape, base)
    if size > low:
        yield "proper_prefix_different_lengths", payload(base[:-1], base)


def _counted_keys(sections, statement, max_bytes):
    if len(sections) != 2 or sections[0].get("repeat", 1) != 1:
        return
    fields = sections[0]["fields"]
    words = _fixed_word_fields(sections[1], 1)
    if (
        len(fields) != 1
        or not words
        or fields[0].get("type", "int") != "int"
        or fields[0].get("count", 1) != 1
        or sections[1].get("repeat") != "$" + fields[0]["name"]
    ):
        return
    counts, field = fields[0], words[0]
    if type(counts["min"]) is not int or type(counts["max"]) is not int:
        return
    count = min(counts["max"], max(counts["min"], 4))
    if not 2 <= count <= 16:
        return
    available = max_bytes - len(str(count)) - 1
    size = min(MAX_WORD, available // count - 1, field["max"])
    letters = sorted(set(field["alphabet"]))
    if (
        size < max(2, field["min"])
        or len(letters) < 2
        or not all(letter.isascii() for letter in letters)
    ):
        return

    width = 0
    capacity = 1
    while capacity < count:
        capacity *= len(letters)
        width += 1
    if width >= size:
        return
    words = []
    base = len(letters)
    for index in range(count):
        suffix = [letters[0]] * width
        for j in range(width - 1, -1, -1):
            index, digit = divmod(index, base)
            suffix[j] = letters[digit]
        words.append(letters[0] * (size - width) + "".join(suffix))

    def payload(keys):
        return (f"{len(keys)}\n" + "\n".join(keys) + "\n").encode()

    yield "distinct_common_prefix_keys", payload(words)
    yield "reordered_common_prefix_keys", payload(words[::-1])
    if REPEATED_CONTEXT.search(statement) and not DISTINCT_CONTEXT.search(statement):
        words[-1] = words[0]
        yield "repeated_key_with_near_matches", payload(words)


def _sample_word_fields(grammar, sample):
    if len(sample) > 16_384 or not grammar.valid(sample, expanded=True):
        return None, ()
    try:
        rows = [line.split() for line in sample.decode().splitlines()]
    except UnicodeDecodeError:
        return None, ()
    names = {}
    positions = []
    row = 0
    try:
        for section in grammar.spec["sections"]:
            for _ in range(bound(section.get("repeat", 1), names)):
                column = 0
                for field in section["fields"]:
                    count = bound(field.get("count", 1), names)
                    if field.get("type", "int") == "word":
                        for i in range(column, column + count):
                            word = rows[row][i]
                            alphabet = tuple(dict.fromkeys(field["alphabet"]))
                            if len(word) >= 2 and len(alphabet) >= 2:
                                positions.append((row, i, word, alphabet))
                    elif count == 1:
                        names[field["name"]] = int(rows[row][column])
                    column += count
                row += 1
    except (IndexError, ValueError):
        return None, ()
    return rows, positions


def _sample_cases(grammar, samples, statement):
    distinct = DISTINCT_CONTEXT.search(statement) is not None
    for sample in islice(samples, 2):
        rows, positions = _sample_word_fields(grammar, sample)
        for row, column, old, alphabet in positions[:2]:
            for name, index in (
                ("sample_changed_last_character", -1),
                ("sample_changed_first_character", 0),
            ):
                letters = list(old)
                letters[index] = next(
                    letter for letter in alphabet if letter != letters[index]
                )
                replacement = "".join(letters)
                if distinct and any(
                    replacement == word and (r, c) != (row, column)
                    for r, c, word, _ in positions
                ):
                    continue
                modified = [line.copy() for line in rows]
                modified[row][column] = replacement
                yield (
                    name,
                    ("\n".join(" ".join(line) for line in modified) + "\n").encode(),
                )


def string_equality_cases(grammar, samples, statement, *, max_bytes):
    """Compare ordinary exact equality cases with the caller's trusted oracle."""
    if grammar is None or not string_probes_apply(statement):
        return
    spec = grammar.spec
    if spec["kind"] == "word":
        candidates = _word_cases(spec, statement, max_bytes)
    elif spec["kind"] == "rows":
        sections = spec["sections"]
        candidates = chain(
            dictionary_cases(sections, statement, max_bytes=max_bytes),
            _pair_cases(sections, max_bytes, statement),
            _counted_keys(sections, statement, max_bytes),
            _sample_cases(grammar, samples, statement),
        )
    else:
        return
    seen = set()
    for name, data in candidates:
        if (
            len(data) <= max_bytes
            and data not in seen
            and grammar.valid(data, expanded=True)
        ):
            seen.add(data)
            yield name, data
