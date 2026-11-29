"""Recognize closed, canonical integer-array input sections without a model."""

import re

from .inputs import Grammar

INPUT = re.compile(
    r"(?im)^\s*(?:#{1,6}\s+)?(?:\*\*)?(?:формат ввода|ввод|input(?: format)?)(?:\*\*)?[ \t]*:?[ \t]*$"
)
AFTER = re.compile(
    r"(?im)^\s*(?:#{1,6}\s+)?(?:\*\*)?(?:формат вывода|вывод|output(?: format)?|примеры?|examples?)(?:\*\*)?[ \t]*:?[ \t]*$"
)
EXTRA = re.compile(
    r"\b(?:гарантируется|попарно различн\w*|дан (?:отсортированн\w*|невозрастающ\w*|неубывающ\w*) массив|"
    r"strictly (?:increasing|decreasing)|(?:all|every|each) (?:array )?(?:elements?|numbers?|values?) (?:are|is|must be)|"
    r"(?:given|input) array is (?:sorted|nondecreasing|nonincreasing)|it is guaranteed)\b",
    re.IGNORECASE,
)
ARRAY_INTEGER = re.compile(
    r"\b(?:массив\w*\s+(?:целых(?:\s+неотрицательных)?|неотрицательных\s+целых)\s+чисел|array\s+of\s+(?:nonnegative\s+|non-negative\s+|signed\s+)?integers)\b",
    re.IGNORECASE,
)
NONNEGATIVE = re.compile(r"неотрицательн|non[- ]?negative", re.IGNORECASE)

ATOM = r"[0-9]{1,31}(?:\s*\^\s*[0-9]{1,2})?"
NUMBER = rf"[+-]?\s*{ATOM}(?:\s*\*\s*{ATOM}){{0,3}}"
FIRST = r"(?:(?:в первой строке(?: входного файла)? (?:содержится|задано|записано|дано)|первая строка(?: входного файла)? (?:содержит|задаёт))|(?:the )?first line(?: of (?:the )?input)? (?:contains|gives))"
SECOND = r"(?:(?:во второй строке(?: входного файла)? (?:содержатся|заданы|записаны|даны)|вторая строка(?: входного файла)? содержит)|(?:the )?(?:second|next) line(?: of (?:the )?input)? contains)"
NOUN_N = r"(?:(?:одно |an? |one |a single )?(?:целое число|число|integer) |(?:длину массива|the (?:array length|length of the array|number of elements)) )?"
DESC_N = r"(?:\s*(?:[—–-]|,)\s*(?:количество элементов массива|длина массива|the (?:array length|size of the array|length of the array|number of (?:elements|integers))(?: in the array)?))?"
NOUN_T = r"(?:(?:одно |an? |one |a single )?(?:целое число|число|integer) |число (?:наборов входных данных|наборов|тестов)|the number of test cases)?\s*"
DESC_T = r"(?:\s*(?:[—–-]|,)\s*(?:число (?:наборов входных данных|наборов|тестов)|the number of test cases))?"
BOUNDS = r"\s*\(([^()]*)\)\s*[.;]?\s*"
FOR_CASE = r"(?:для каждого (?:набора(?: входных данных)?|теста)|for (?:each|every) test case)\s*[:,]\s*"
ITEMS = r"(?:целых чисел|целых неотрицательных чисел|неотрицательных целых чисел|чисел|integers|(?:nonnegative|non-negative) integers|numbers)"
INDEXES = (
    r"(?:\s+a_i|\s+a_1\s*,\s*a_2\s*,\s*\.\.\.\s*,\s*a_n|\s+a_1\s*,\s*\.\.\.\s*,\s*a_n)?"
)
SPACES = (
    r"(?:\s*,?\s*(?:раздел[её]нных пробелами|(?:separated by spaces|space-separated)))?"
)
ARRAY = rf"{SECOND}\s+n\s+({ITEMS}){INDEXES}{SPACES}{BOUNDS}"
LENGTH = rf"{FIRST}\s+{NOUN_N}n{DESC_N}{BOUNDS}"
CASES = rf"{FIRST}\s+{NOUN_T}t{DESC_T}{BOUNDS}"
TOTAL = (
    r"(?:(?:гарантируется, что|it is guaranteed that)\s+)?"
    r"(?:сумма n по всем (?:наборам(?: входных данных)?|тестам)|(?:the )?(?:sum|total) of n (?:over|across|for) all test cases)\s+"
    rf"(не превышает|does not exceed|is at most|is no greater than|строго меньше|is less than)\s+({NUMBER})\s*\.?"
)
STRICT_TOTAL = {"строго меньше", "is less than"}
ROW_COUNT = re.compile(rb"[ \t]*[0-9]{1,35}[ \t]*")
SINGLE = re.compile(LENGTH + ARRAY, re.IGNORECASE)
BATCH = re.compile(CASES + FOR_CASE + LENGTH + ARRAY + TOTAL, re.IGNORECASE)


def _text(value):
    value = re.sub(r"(?m)^\s*[-*]\s+", "", value)
    for old, new in (
        (r"\\(?:leqslant|leq|le)\b|≤", "<="),
        (r"\\(?:geqslant|geq|ge)\b|≥", ">="),
        (r"\\(?:cdot|times)\b|[·×]", "*"),
        (r"\\(?:dots|ldots|cdots)\b|…", "..."),
        (r"\\[,;!]|\\\(|\\\)|\$|`", ""),
        (r"[−﹣]", "-"),
        (r"\^\s*\{([0-9]{1,2})\}", r"^\1"),
        (r"_\{([a-zA-Z0-9])\}", r"_\1"),
        (r"\*\*\s*(?=[0-9])", "^"),
        (r"(?<=\d)_(?=\d)", ""),
    ):
        value = re.sub(old, new, value)
    return " ".join(value.split())


def _number(value):
    sign = -1 if value.startswith("-") else 1
    magnitude = 1
    for factor in value.lstrip("+- ").split("*"):
        raw_base, sep, exponent = factor.partition("^")
        base = int(raw_base)
        power = int(exponent) if sep else 1
        if not base and not power:
            raise ValueError("Undefined integer power")
        magnitude *= base**power
        if magnitude > 10**30:
            raise ValueError("Unsupported integer bound")
    return sign * magnitude


def _interval(text, variable):
    prefix = rf"\s*({NUMBER})\s*([<>]=?)\s*(?:{variable})\s*([<>]=?)\s*({NUMBER})\s*"
    match = re.fullmatch(prefix, text, flags=re.IGNORECASE)
    if not match or match[2][0] != match[3][0]:
        raise ValueError("Expected a two-sided integer interval")
    left, right = _number(match[1].strip()), _number(match[4].strip())
    if match[2][0] == ">":
        left, right = right, left
        low, high = match[3], match[2]
    else:
        low, high = match[2], match[3]
    return [left + (len(low) == 1), right - (len(high) == 1)]


def valid_static_array_layout(spec, data):
    """Check the literal line layout of a statically recognized array input."""
    rows = iter(data.splitlines())

    def read_count(row):
        if not ROW_COUNT.fullmatch(row):
            raise ValueError("Expected a single size on its own line")
        return int(row)

    try:
        count = read_count(next(rows)) if "cases" in spec else 1
        for index in range(count):
            size = read_count(next(rows))
            items = next(rows, None)
            if items is None:
                return size == 0 and index + 1 == count
            if len(items.split()) != size:
                return False
        return next(rows, None) is None
    except (StopIteration, ValueError):
        return False


def _sample_valid(grammar, sample):
    value = sample.get("input") if isinstance(sample, dict) else sample
    if isinstance(value, str):
        value = value.encode()
    return (
        isinstance(value, bytes)
        and grammar.valid(value, expanded=True)
        and valid_static_array_layout(grammar.spec, value)
    )


def infer_array_grammar(statement, samples):
    """Return explicit integer-array bounds when the entire input section matches."""
    start = INPUT.search(statement)
    if not start or not (end := AFTER.search(statement, start.end())):
        return None
    if EXTRA.search(statement[: start.start()]) or EXTRA.search(statement[end.end() :]):
        return None
    body = statement[start.end() : end.start()]
    if len(body) > 4096:
        return None
    body = _text(body)
    try:
        if match := SINGLE.fullmatch(body):
            size, items, value = match.groups()
            grammar = {
                "kind": "array",
                "size": _interval(size, "n"),
                "value": _interval(value, "a_i"),
            }
        elif match := BATCH.fullmatch(body):
            count, size, items, value, relation, total = match.groups()
            grammar = {
                "kind": "array",
                "cases": _interval(count, "t"),
                "size": _interval(size, "n"),
                "value": _interval(value, "a_i"),
                "total_size": _number(total) - (relation.lower() in STRICT_TOTAL),
            }
            if grammar["cases"][0] * grammar["size"][0] > grammar["total_size"]:
                return None
        else:
            return None
        declaration = ARRAY_INTEGER.search(statement[: start.start()])
        if items.lower() in {"чисел", "numbers"} and not declaration:
            return None
        if grammar["value"][0] < 0 and (
            NONNEGATIVE.search(items)
            or declaration
            and NONNEGATIVE.search(declaration[0])
        ):
            return None
        typed = Grammar(grammar)
        if all(_sample_valid(typed, sample) for sample in samples):
            return grammar
    except (ValueError, UnicodeError):
        return None
    return None
