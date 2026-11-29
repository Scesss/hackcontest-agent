"""Build bounded overlaps for dictionaries matched against independent messages."""

import re
from itertools import islice, product

_DICTIONARY = re.compile(
    r"\b(?:словар\w*|шаблон\w*|dictionary|patterns?|ахо[- ]корасик\w*|aho[- ]corasick)\b",
    re.IGNORECASE,
)
_OCCURRENCES = re.compile(
    r"\b(?:вхожден\w*|совпаден\w*|перекрыва\w*|occurrences?|match(?:es|ing)?|overlaps?)\b",
    re.IGNORECASE,
)
_MAX_RECORDS = 16
_MAX_WORD = 128


def dictionary_pattern_context(statement):
    return (
        _DICTIONARY.search(statement) is not None
        and _OCCURRENCES.search(statement) is not None
    )


def _scalar(field, kind):
    return (
        field.get("type", "int") == kind
        and field.get("count", 1) == 1
        and type(field["min"]) is int
        and type(field["max"]) is int
    )


def _layout(sections):
    if len(sections) != 3:
        return None
    header, dictionary, texts = sections
    counts = header["fields"]
    if (
        header.get("repeat", 1) != 1
        or len(counts) != 2
        or any(not _scalar(field, "int") for field in counts)
    ):
        return None
    fields = []
    for section, count in zip((dictionary, texts), counts, strict=True):
        words = section["fields"]
        if (
            section.get("repeat") != "$" + count["name"]
            or len(words) != 1
            or not _scalar(words[0], "word")
            or not words[0]["alphabet"].isascii()
            or not 1 <= count["min"] <= min(count["max"], _MAX_RECORDS)
            or not 1 <= words[0]["min"] <= min(words[0]["max"], _MAX_WORD)
        ):
            return None
        fields.append(words[0])
    return counts, fields


def _pad(records, count, field):
    if len(records) > min(count["max"], _MAX_RECORDS) or any(
        not field["min"] <= len(record) <= field["max"] for record in records
    ):
        return None
    records = list(records)
    seen = set(records)
    alphabet = tuple(sorted(set(field["alphabet"])))
    for size in range(field["min"], min(field["max"], _MAX_WORD) + 1):
        if len(records) >= count["min"]:
            return records
        for letters in islice(product(alphabet, repeat=size), _MAX_RECORDS):
            word = "".join(letters)
            if word not in seen:
                seen.add(word)
                records.append(word)
                if len(records) >= count["min"]:
                    return records
    return records if len(records) >= count["min"] else None


def dictionary_cases(sections, statement, *, max_bytes):
    if not dictionary_pattern_context(statement) or not (layout := _layout(sections)):
        return
    (pattern_count, text_count), (pattern, text) = layout
    shared = sorted(set(pattern["alphabet"]) & set(text["alphabet"]))
    if not shared:
        return
    a = shared[0]
    b = shared[-1]
    short = a * pattern["min"]
    long = b + short
    overlap = a * max(2, pattern["min"])
    candidates = (
        (
            "dictionary_suffix_chain",
            (short, long),
            (long + a * max(0, text["min"] - len(long)),),
        ),
        (
            "dictionary_overlapping_matches",
            (overlap,),
            (a * max(text["min"], len(overlap) + 1),),
        ),
        (
            "dictionary_message_boundary",
            (a * max(pattern["min"], 2 * text["min"]),),
            (
                a * text["min"],
                a * max(text["min"], pattern["min"] - text["min"]),
            ),
        ),
    )
    for name, patterns, texts in candidates:
        if any(len(value) > _MAX_WORD for value in (*patterns, *texts)):
            continue
        patterns = _pad(patterns, pattern_count, pattern)
        texts = _pad(texts, text_count, text)
        if patterns is None or texts is None:
            continue
        data = (
            "\n".join((f"{len(patterns)} {len(texts)}", *patterns, *texts)) + "\n"
        ).encode()
        if len(data) <= max_bytes:
            yield name, data
