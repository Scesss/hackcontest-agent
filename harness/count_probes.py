"""Build large, structured inputs from counted word and graph layouts."""

import re
from itertools import chain, islice

FILE_LIMIT = re.compile(
    r"(?:размер\s+вход\w*|input\s+(?:file\s+)?size|size\s+of\s+(?:the\s+)?input)"
    r"[^.!?;\n]{0,80}?(?:не\s+превышает|at\s+most|up\s+to|≤|<=)"
    r"\s*\$?\s*([0-9]{1,9})\s*(МиБ|МБ|KiB|MiB|KB|MB|КиБ|КБ)\b",
    re.IGNORECASE,
)
GRAPH = re.compile(r"\b(?:граф\w*|р[её]бр\w*|graphs?|edges?)\b", re.IGNORECASE)
PARALLEL = re.compile(
    r"(?:может\s+содержать|допуска\w*|разреш\w*)[^.!?;\n]{0,28}"
    r"(?:кратн\w*|параллельн\w*)\s+р[её]бр\w*|"
    r"(?:may\s+(?:contain|have)|allows?)\s+(?:parallel|multiple)\s+edges",
    re.IGNORECASE,
)


def _int_interval(field):
    minimum, maximum = field["min"], field["max"]
    if type(minimum) is int and type(maximum) is int and 0 <= minimum <= maximum:
        return minimum, maximum
    return None


def _tail(samples, sections):
    if len(sections) == 2:
        return b""
    for sample in islice(samples, 3):
        lines = sample.splitlines(keepends=True)
        if not lines or len(lines[0].split()) != 1 or not lines[0].strip().isdigit():
            continue
        n = int(lines[0])
        if 0 < n < len(lines) - 1 and all(
            len(row.split()) == 1 for row in lines[1 : n + 1]
        ):
            result = b"".join(lines[n + 1 :])
            if result and not result.endswith(b"\n"):
                result += b"\n"
            return result
    return None


def _word_layout(sections, samples):
    header = sections[0]["fields"]
    words = sections[1]["fields"]
    if (
        len(header) != 1
        or len(words) != 1
        or sections[1].get("repeat") != "$" + header[0]["name"]
        or words[0].get("type") != "word"
        or not (count_interval := _int_interval(header[0]))
        or not (length_interval := _int_interval(words[0]))
    ):
        return None
    alphabet = words[0]["alphabet"]
    if not alphabet.isascii():
        return None
    tail = _tail(samples, sections)
    if tail is None:
        return None
    return count_interval, length_interval, alphabet, tail


def _fit_count(maximum, length, available):
    count = min(maximum, max(0, (available - 2) // (length + 1)))
    while count > 0 and len(str(count)) + 1 + count * (length + 1) > available:
        count -= 1
    return count


def _longest_word(length_maximum, count_minimum, available):
    return min(
        length_maximum, (available - len(str(count_minimum)) - 1) // count_minimum - 1
    )


def _counted_words(layout, max_bytes):
    count_interval, length_interval, alphabet, tail = layout
    minimum, maximum = count_interval
    minimum = max(1, minimum)
    length_minimum, length_maximum = length_interval
    available = max_bytes - len(tail)
    length = _longest_word(length_maximum, minimum, available)
    if length < max(1, length_minimum):
        return None
    count = _fit_count(maximum, length, available)

    letters = tuple(dict.fromkeys(sorted(alphabet)))
    if len(letters) < 2:
        return None
    if length > 1 and letters[0] == "0" and all(letter.isdigit() for letter in letters):
        # A fixed leading digit avoids decimal representations with a leading zero.
        fixed_prefix = 1
    else:
        fixed_prefix = 0
    if length - fixed_prefix < count.bit_length():
        count = min(count, len(letters) ** (length - fixed_prefix))
    if count < minimum:
        return None

    width = 0
    capacity = 1
    while capacity < count:
        width += 1
        capacity *= len(letters)
    prefix = letters[-1] * (length - width)
    output = bytearray(f"{count}\n".encode())
    base = len(letters)
    for i in range(count):
        suffix = [letters[0]] * width
        for j in range(width - 1, -1, -1):
            i, digit = divmod(i, base)
            suffix[j] = letters[digit]
        output.extend((prefix + "".join(suffix) + "\n").encode())
    output.extend(tail)
    return bytes(output)


def _repeated_decimals(layout, samples, max_bytes):
    count_interval, length_interval, alphabet, tail = layout
    if any(letter not in "0123456789" for letter in alphabet):
        return
    minimum, maximum = count_interval
    minimum = max(1, minimum)
    length_minimum, length_maximum = length_interval
    length_minimum = max(1, length_minimum)
    available = max_bytes - len(tail)
    largest = _longest_word(length_maximum, minimum, available)
    if largest < length_minimum:
        return

    # A published shortest token keeps its semantics when duplicates are allowed.
    digit = max(alphabet).encode()
    short = digit * length_minimum
    for sample in samples:
        _, _, remaining = sample.partition(b"\n")
        token = remaining.split(b"\n", 1)[0].strip()
        if (
            len(token) == length_minimum
            and not set(token) - set(alphabet.encode())
            and (length_minimum == 1 or not token.startswith(b"0"))
        ):
            short = token
            break
    for name, word in (
        ("max_decimal_queries", short),
        ("max_decimal_digits", digit * largest),
    ):
        if len(word) > 1 and word.startswith(b"0"):
            continue
        count = _fit_count(maximum, len(word), available)
        if count >= minimum:
            yield name, f"{count}\n".encode() + (word + b"\n") * count + tail


def _plain_integer_fields(section, number):
    return len(section["fields"]) == number and all(
        field.get("type", "int") == "int" and field.get("count", 1) == 1
        for field in section["fields"]
    )


def _path_bytes(size, repetitions, has_endpoints):
    total = 0
    start = 1
    width = 1
    while start <= size:
        end = min(size + 1, start * 10)
        total += (end - start) * width
        start *= 10
        width += 1
    size_width = len(str(size))
    edges = repetitions * (size - 1)
    level_bytes = (2 * total - 1 - size_width + 2 * (size - 1)) * repetitions
    header_bytes = size_width + len(str(edges)) + 2
    return level_bytes + header_bytes + (size_width + 3 if has_endpoints else 0)


def _path_rows(sections, statement, max_bytes):
    if (
        len(sections) not in (2, 3)
        or not GRAPH.search(statement)
        or not _plain_integer_fields(sections[0], 2)
        or not _plain_integer_fields(sections[1], 2)
    ):
        return
    vertex_count, edge_count = sections[0]["fields"]
    if (
        sections[1].get("repeat") != "$" + edge_count["name"]
        or not (vertex_interval := _int_interval(vertex_count))
        or not (edge_interval := _int_interval(edge_count))
        or any(
            field["max"] != "$" + vertex_count["name"]
            for field in sections[1]["fields"]
        )
        or (
            len(sections) == 3
            and (
                not _plain_integer_fields(sections[2], 2)
                or sections[2].get("repeat", 1) != 1
            )
        )
    ):
        return
    vertex_low, vertex_high = vertex_interval
    edge_low, edge_high = edge_interval
    variants = [(1, "max_simple_path", vertex_high)]
    if PARALLEL.search(statement):
        variants.append((2, "parallel_shortest_path", max(65, vertex_low)))
    for repetitions, name, desired in variants:
        feasible = min(vertex_high, desired, edge_high // repetitions + 1)
        low, high = 1, feasible
        while low < high:
            mid = (low + high + 1) // 2
            if _path_bytes(mid, repetitions, len(sections) == 3) <= max_bytes:
                low = mid
            else:
                high = mid - 1
        size = low
        if size < max(2, vertex_low) or (size - 1) * repetitions < edge_low:
            continue
        output = bytearray(f"{size} {(size - 1) * repetitions}\n".encode())
        for a in range(1, size):
            output.extend(f"{a} {a + 1}\n".encode() * repetitions)
        if len(sections) == 3:
            output.extend(f"1 {size}\n".encode())
        yield name, bytes(output)


def counted_cases(grammar, samples, statement, *, max_bytes):
    """Yield verified large cases for recognizable line-oriented shapes."""
    if grammar is None or grammar.spec["kind"] != "rows":
        return
    sections = grammar.spec["sections"]
    if len(sections) < 2 or sections[0].get("repeat", 1) != 1:
        return
    match = FILE_LIMIT.search(statement)
    if match:
        number, unit = match.groups()
        normalized = unit.casefold()
        power = 2 if normalized[0] in "mм" else 1
        binary_limit = int(number) * 1024**power
        binary_unit = "i" in normalized or "и" in normalized
        # A task byte limit can resolve the short notation MB or Мб in the statement.
        stated_limit = (
            binary_limit
            if binary_unit or max_bytes == binary_limit
            else int(number) * 1000**power
        )
        max_bytes = min(max_bytes, stated_limit)
    samples = tuple(islice(samples, 3))
    layout = _word_layout(sections, samples)
    candidates = _path_rows(sections, statement, max_bytes)
    if layout is not None:
        words = _counted_words(layout, max_bytes)
        candidates = chain(
            (("max_common_prefix_words", words),),
            _repeated_decimals(layout, samples, max_bytes),
            candidates,
        )
    seen = set()
    for name, data in candidates:
        if (
            data
            and len(data) <= max_bytes
            and data not in seen
            and grammar.valid(data, expanded=True)
        ):
            seen.add(data)
            yield name, data
