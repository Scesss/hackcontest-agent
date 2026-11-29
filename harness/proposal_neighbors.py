"""Explore small, grammar-checked variations of an existing proposed input."""

import re
from bisect import bisect_left
from dataclasses import dataclass
from itertools import chain, islice, zip_longest

from .inputs import INPUT_BYTES
from .rows import bound


@dataclass(frozen=True)
class Token:
    start: int
    end: int
    row: int
    text: str


def _lines(text):
    offset = 0
    for index, line in enumerate(text.splitlines(keepends=True)):
        yield [
            Token(offset + m.start(), offset + m.end(), index, m.group())
            for m in re.finditer(r"\S+", line)
        ]
        offset += len(line)


def _row_fields(spec, lines):
    sections = spec["sections"]
    references = {
        value[1:]
        for section in sections
        for value in chain(
            (section.get("repeat"),),
            (f.get(key) for f in section["fields"] for key in ("count", "min", "max")),
        )
        if isinstance(value, str) and value.startswith("$")
    }
    names = {}
    rows = iter(lines)
    for section in sections:
        for _ in range(bound(section.get("repeat", 1), names)):
            row = iter(next(rows))
            for field in section["fields"]:
                count = bound(field.get("count", 1), names)
                interval = (bound(field["min"], names), bound(field["max"], names))
                for token in islice(row, count):
                    if field.get("type") == "word":
                        yield token, field["alphabet"]
                    else:
                        if count == 1:
                            names[field["name"]] = int(token.text)
                        if count != 1 or field["name"] not in references:
                            yield token, interval


def _fields(spec, lines):
    kind = spec["kind"]
    if kind == "rows":
        yield from _row_fields(spec, lines)
        return
    tokens = chain.from_iterable(lines)
    count = int(next(tokens).text) if "cases" in spec else 1
    for _ in range(count):
        if kind == "word":
            yield next(tokens), spec["alphabet"]
        elif kind == "integer":
            yield next(tokens), spec["value"]
        else:
            size = int(next(tokens).text)
            if kind == "array":
                for token in islice(tokens, size):
                    yield token, spec["value"]
            else:
                edges = int(next(tokens).text)
                for token in islice(tokens, 2 * edges):
                    yield token, (1, size)


def _word_values(token, alphabet, adjacent):
    word = token.text
    alphabet_set = set(alphabet)
    prefix = word[: max(1, (len(word) + 1) // 2)]
    choices = (
        ("word_prefix", (prefix * 2)[: len(word)]),
        ("word_reverse", word[::-1]),
        ("word_adjacent_letters", word[:1] + word[0] + word[2:]),
        ("word_repeated_letter", word[0] * len(word)),
        ("word_adjacent_key", adjacent),
        (
            "word_changed_last",
            word[:-1] + next((ch for ch in alphabet if ch != word[-1]), word[-1]),
        ),
    )
    seen = {word}
    for label, value in choices:
        if (
            value
            and len(value) == len(word)
            and value not in seen
            and set(value) <= alphabet_set
        ):
            seen.add(value)
            yield label, value


def _number_values(token, bounds):
    value = int(token.text)
    low, high = bounds
    power = 10 ** max(0, len(str(abs(value))) - 1)
    centers = [0, low, high]
    for mark in (
        power,
        10 * power,
        2**7,
        2**8,
        2**15,
        2**16,
        2**31,
        2**32,
        2**53,
        2**63,
    ):
        centers.extend((mark, -mark))
    nearby = sorted(
        {c + offset for c in centers for offset in (-1, 0, 1)},
        key=lambda n: (abs(n - value), n),
    )
    neighbors = sorted((value - 1, value + 1), key=lambda n: n not in centers)
    for point in dict.fromkeys(chain(neighbors, nearby)):
        if low <= point <= high and point != value:
            yield str(point)


def _mutations(words, numbers):
    numbers = [(token, bounds) for token, bounds in numbers if bounds[0] < bounds[1]]
    positions = [token.start for token, _ in numbers]
    selected = set(range(min(16, len(numbers))))
    for token, _ in words[:4]:
        i = bisect_left(positions, token.start)
        selected.update(range(max(0, i - 3), min(len(numbers), i + 3)))
    number_options = [
        (token, list(islice(_number_values(token, bounds), 3)))
        for token, bounds in (numbers[i] for i in sorted(selected))
    ]
    number_options = [(token, values) for token, values in number_options if values]
    word_options = []
    for index, (token, alphabet) in enumerate(words[:4]):
        neighbor = next(
            (
                words[i][0].text
                for i in (index - 1, index + 1)
                if 0 <= i < len(words)
                and len(words[i][0].text) == len(token.text)
                and words[i][0].text != token.text
                and set(words[i][0].text) <= set(alphabet)
            ),
            None,
        )
        for label, value in _word_values(token, alphabet, neighbor):
            word_options.append((token, value, label))

    def words_only():
        options = word_options
        if number_options:
            priorities = (
                "word_adjacent_key",
                "word_adjacent_letters",
                "word_repeated_letter",
            )
            options = sorted(
                options,
                key=lambda option: (
                    priorities.index(option[2])
                    if option[2] in priorities
                    else len(priorities)
                ),
            )
        used = set()
        later = []
        for token, value, label in options:
            case = label, ((token, value),)
            if label in used:
                later.append(case)
                continue
            used.add(label)
            yield case
        yield from later

    def jointly():
        if not number_options:
            return
        for index, (token, value, label) in enumerate(word_options):
            numeric, values = min(
                number_options,
                key=lambda n: (
                    abs(n[0].row - token.row),
                    abs(n[0].start - token.start),
                ),
            )
            yield (
                f"{label}_and_number",
                ((token, value), (numeric, values[index % len(values)])),
            )

    def numbers_only():
        for i, (first, replacements) in enumerate(number_options[:4]):
            if i + 1 < len(number_options):
                second, others = number_options[i + 1]
                yield (
                    "numeric_pair",
                    (
                        (first, replacements[0]),
                        (second, others[min(1, len(others) - 1)]),
                    ),
                )
            for value in replacements:
                yield "numeric_neighbor", ((first, value),)

    for group in zip_longest(jointly(), words_only(), numbers_only()):
        yield from (change for change in group if change is not None)


def proposal_neighbors(grammar, data: bytes, *, max_bytes: int, limit: int = 6):
    """Yield a bounded set of (label, bytes) with all size fields preserved."""
    cap = min(INPUT_BYTES, max_bytes)
    if grammar is None or limit < 1 or not 0 < len(data) <= cap:
        return
    try:
        source = data.decode()
        if not grammar.valid(data, expanded=True):
            return
        words, numbers = [], []
        for token, constraint in _fields(grammar.spec, _lines(source)):
            (words if isinstance(constraint, str) else numbers).append(
                (token, constraint)
            )
    except (UnicodeError, ValueError, TypeError, StopIteration):
        return
    seen = {data}
    for label, changes in _mutations(words, numbers):
        pieces = []
        last = 0
        for token, value in sorted(changes, key=lambda item: item[0].start):
            pieces.extend((source[last : token.start], value))
            last = token.end
        proposed = ("".join(pieces) + source[last:]).encode()
        if (
            proposed not in seen
            and len(proposed) <= cap
            and grammar.valid(proposed, expanded=True)
        ):
            seen.add(proposed)
            yield label, proposed
            if len(seen) > min(limit, 6):
                return
