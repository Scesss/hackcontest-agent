"""Generate a bounded set of deterministic inputs for differential checks."""

import random
import re
from itertools import chain, combinations, islice, product, zip_longest
from math import isqrt

from .baseline import boundary_input
from .count_probes import counted_cases
from .exhaust_probes import exhaustive_cases, segment_cases, segment_probes_apply
from .inputs import EXPANDED_INPUT_BYTES, MAX_ITEMS
from .interaction_probes import interaction_cases
from .multiplicity_probes import multiplicity_applies, multiplicity_cases
from .operation_probes import structured_cases
from .planning_probes import EXACT_ITEMS, schedule_and_knapsack_cases
from .polygon_probes import polygon_cases
from .recurrence_probes import FIBONACCI, fibonacci_cases
from .rows import bound
from .scale_probes import (
    GEOMETRY,
    geometry_max_cases,
    geometry_small_cases,
    scale_cases,
)
from .sequence_probes import OPERATIONS, operation_sequence_cases
from .string_probes import string_equality_cases, string_probes_apply
from .tree_probes import COLORED_BST, tree_cases
from .tree_quota_probes import tree_quota_applies, tree_quota_cases
from .weighted_paths import weighted_path_cases, weighted_paths_apply
from .xor_probes import XOR_TASK, seeded_xor_cases, xor_prefix_cases

PROBE_TOOLS = {
    "boundary_maximum": "Build an input at the legal size and value maxima of the grammar.",
    "small_edge_cases": "Build compact edge cases such as ties, periods, paths, and boundary values.",
    "counted_maximum": "Build counted common-prefix words, shortest or longest decimal queries, or large paths.",
    "coupled_boundaries": "Change related sample values together to test equality, thresholds, and divisibility.",
    "planning_boundaries": "Check daily intervals and knapsack weight/value choices with valid short inputs.",
    "segment_boundaries": "Check endpoint contact, collinear overlap, and fractional or out-of-range crossings.",
    "polygon_boundaries": "Place a point on edges, near an exact vertex, or around concave parts of a simple polygon.",
    "math_stress": "Enumerate low-dimensional arithmetic cases, exact orientation, word periods, and signed arrays.",
    "fibonacci_boundaries": "Check exact Fibonacci terms around index cutoffs and the decimal length limit.",
    "numeric_boundaries": "Check zero, signs, and values around squares, powers of two, and integer-width limits.",
    "colored_tree": "Check ancestor order, color and path invariants in a colored binary search tree.",
    "geometry_shapes": "Build small point configurations and nonoverlapping cuboids to check geometric choices.",
    "geometry_maximum": "Fill a stated geometry size bound using distinct points or disjoint cuboid layers.",
    "sample_scale": "Scale coordinates and dimensions from a sample together, preserving its structure.",
    "xor_seeded_ties": "Check tied XOR pivots whose secondary order uses a fixed signed MT19937 priority.",
    "xor_prefixes": "Create arrays with related prefix XORs or long cancellation for XOR range and mask algorithms.",
    "sample_neighbors": "Change a value, a letter, or same-width row order in a published example.",
    "large_shapes": "Build varied maximum-size arrays and words with ordered or alternating patterns.",
    "weighted_paths": "Check tied costs with different hop counts, parallel edges, and changing route queries.",
    "tree_quota": "Build small weighted trees with competing child choices and an exact selection quota.",
    "modular_multiplicity": "Create repeated increasing layers so the number of optimal index choices crosses the modulus.",
    "structured_sequences": "Build graph topology and interacting update/query sequences using named row roles.",
    "structural_shapes": "Check array peaks and plateaus, string symmetry, and graph cycles or components.",
    "string_equality": "Compare exact string borders, unequal near matches and permitted key repetitions.",
    "operation_sequences": "Recombine a published operation trace to check adjacent order and repeated updates or reads.",
}
SAMPLE_TOOLS = {
    "sample_neighbors",
    "sample_scale",
    "geometry_maximum",
    "geometry_shapes",
    "colored_tree",
    "operation_sequences",
}

TOOL_KINDS = {
    "numeric_boundaries": {"integer", "array", "rows"},
    "fibonacci_boundaries": {"rows"},
    "coupled_boundaries": {"array", "rows"},
    "planning_boundaries": {"rows"},
    "polygon_boundaries": {"rows"},
    "segment_boundaries": {"rows"},
    "structural_shapes": {"array", "word", "graph"},
    "structured_sequences": {"rows"},
    "weighted_paths": {"rows"},
    "tree_quota": {"rows"},
    "modular_multiplicity": {"rows"},
    "math_stress": {"integer", "array", "word", "rows"},
    "large_shapes": {"array", "word"},
    "string_equality": {"word", "rows"},
    "counted_maximum": {"rows"},
    "xor_prefixes": {"array"},
    "xor_seeded_ties": {"array"},
}


def tool_applies(name, grammar, statement):
    kind = grammar.spec["kind"] if grammar else None
    if name in TOOL_KINDS and kind not in TOOL_KINDS[name]:
        return False
    if name == "weighted_paths":
        return weighted_paths_apply(grammar, statement)
    if name == "tree_quota":
        return tree_quota_applies(grammar, statement)
    if name == "modular_multiplicity":
        return multiplicity_applies(grammar, statement)
    if name == "segment_boundaries":
        return segment_probes_apply(grammar, statement)
    if name == "operation_sequences":
        return bool(OPERATIONS.search(statement))
    if name == "string_equality":
        return string_probes_apply(statement) and (
            kind == "word"
            or any(
                field.get("type") == "word"
                for section in grammar.spec["sections"]
                for field in section["fields"]
            )
        )
    if name == "fibonacci_boundaries":
        return bool(FIBONACCI.search(statement))
    if name == "planning_boundaries":
        return bool(
            re.search(
                r"рюкзак|knapsack|суток|касс|opening hours", statement, re.IGNORECASE
            )
            or EXACT_ITEMS.search(statement)
        )
    if name == "polygon_boundaries":
        return bool(re.search(r"многоугольник|polygon", statement, re.IGNORECASE))
    if name == "colored_tree":
        return bool(COLORED_BST.search(statement))
    if name in {"sample_scale", "geometry_maximum", "geometry_shapes"}:
        return bool(GEOMETRY.search(statement))
    if name in {"xor_prefixes", "xor_seeded_ties"}:
        return bool(XOR_TASK.search(statement))
    return True


def _tiny_array_batch(spec, max_bytes):
    if "cases" not in spec:
        return None
    min_cases, max_cases = spec["cases"]
    cap = min(max_cases, 192)
    if max(2, min_cases) > cap:
        return None
    min_size, max_size = spec["size"]
    low, high = spec["value"]
    alphabet = sorted({low, high, *(n for n in (-1, 0, 1, 2, 3) if low <= n <= high)})
    total_size = spec.get("total_size", 4 * cap)
    space = max_bytes - len(f"{cap}\n")
    batch = []
    for size in range(min_size, min(max_size, 4) + 1):
        for values in product(alphabet, repeat=size):
            if len(batch) == cap or size > total_size:
                break
            if spec.get("distinct") and len(set(values)) != size:
                continue
            if spec.get("sorted") and values != tuple(sorted(values)):
                continue
            record = (f"{size}\n" + " ".join(map(str, values)) + "\n").encode()
            if len(record) <= space:
                batch.append(record)
                space -= len(record)
                total_size -= size
    if len(batch) < max(2, min_cases):
        return None
    return f"{len(batch)}\n".encode() + b"".join(batch)


def _small_numeric(grammar, max_bytes):
    spec = grammar.spec
    if spec["kind"] == "integer":
        for style in ("minimum", "zero", "maximum"):
            yield f"integer_{style}", grammar.case(1, style, seed=0)
        return

    low, high = spec["size"]
    cases = spec.get("cases", (1, 1))[0]
    high = min(high, MAX_ITEMS, spec.get("total_size", high * cases) // cases)
    if spec.get("distinct"):
        high = min(high, spec["value"][1] - spec["value"][0] + 1)
    if low > high:
        return
    if cases > MAX_ITEMS:
        yield "array_tiny_batch", _tiny_array_batch(spec, max_bytes)
        return
    size = min(high, max(low, 4))
    order = "ascending" if spec.get("distinct") else "minimum"
    yield "array_minimum_size", grammar.case(low, order, seed=0)
    if size > 1 and not spec.get("distinct"):
        yield "array_ties", grammar.case(size, "maximum", seed=0)
    yield "array_tiny_batch", _tiny_array_batch(spec, max_bytes)
    for style in ("mixed", "ascending", "descending", "zero"):
        yield f"array_{style}", grammar.case(size, style, seed=0)


def _small_words(grammar):
    spec = grammar.spec
    low, high = spec["size"]
    count = spec.get("cases", (1, 1))[0]
    high = min(high, MAX_ITEMS, spec.get("total_size", high * count) // count)
    if low > high or count > MAX_ITEMS:
        return
    letters = tuple(dict.fromkeys(spec["alphabet"]))
    size = min(high, max(low, 5))
    first, last = letters[0], letters[-1]
    prefix = f"{count}\n" if "cases" in spec else ""
    for name, word in (
        ("word_minimum_size", first * low),
        ("word_uniform", first * size),
        ("word_alternating", (first + last) * (size // 2) + first * (size % 2)),
        ("word_changed_tail", first * (size - 1) + last),
    ):
        yield name, (prefix + (word + "\n") * count).encode()


def _small_graphs(grammar):
    spec = grammar.spec
    low, high = spec["size"]
    count = spec.get("cases", (1, 1))[0]
    high = min(high, MAX_ITEMS, spec.get("total_size", high * count) // count)
    if low > high or count > MAX_ITEMS:
        return
    yield "graph_minimum_size", grammar.case(low, "minimum", seed=0)
    size = min(high, max(low, 4))
    lower, upper = spec["edges"]
    take = min(upper, max(lower, size - 1))
    if take > size * (size - 1) // 2:
        return
    prefix = f"{count}\n" if "cases" in spec else ""
    vertices = range(1, size + 1)
    for name, preferred in (
        ("graph_path", ((i, i + 1) for i in range(1, size))),
        ("graph_star", ((1, i) for i in range(2, size + 1))),
    ):
        edges = dict.fromkeys(chain(preferred, combinations(vertices, 2)))
        rows = "".join(f"{a} {b}\n" for a, b in islice(edges, take))
        yield name, (prefix + (f"{size} {take}\n" + rows) * count).encode()
    yield "graph_dense", grammar.case(size, "maximum", seed=0)


def _small_rows(spec, style, max_bytes, *, numeric_position=None):
    sections = spec["sections"]
    dimensions = {
        reference[1:]
        for section in sections
        for reference in (
            section.get("repeat"),
            *(field.get("count") for field in section["fields"]),
        )
        if isinstance(reference, str)
    }
    names = {}
    output = bytearray()
    for section in sections:
        repeat = bound(section.get("repeat", 1), names)
        if not 0 <= repeat <= MAX_ITEMS:
            return None
        for row in range(repeat):
            tokens = []
            for field in section["fields"]:
                count = bound(field.get("count", 1), names)
                low = bound(field["min"], names)
                high = bound(field["max"], names)
                if not 0 <= count <= MAX_ITEMS or low > high:
                    return None
                for index in range(count):
                    if field.get("type", "int") == "word":
                        size = max(1, low)
                        if size > min(high, MAX_ITEMS, max_bytes):
                            return None
                        value = field["alphabet"][-1 if style == "large_values" else 0]
                        tokens.append(value * size)
                        continue
                    if field["name"] in dimensions:
                        value = min(low + 2, high) if style == "more_rows" else low
                    elif numeric_position is not None:
                        values = _numeric_points(low, high)
                        value = values[
                            min(numeric_position + (index % 2), len(values) - 1)
                        ]
                    elif style == "large_values" or (
                        style in ("mixed", "more_rows") and (len(tokens) + row) % 2
                    ):
                        value = high
                    else:
                        value = low
                    tokens.append(str(value))
                    if count == 1:
                        names[field["name"]] = value
            line = (" ".join(tokens) + "\n").encode()
            if len(output) + len(line) > max_bytes:
                return None
            output.extend(line)
    return bytes(output)


def _small_edge_cases(grammar, max_bytes):
    kind = grammar.spec["kind"]
    if kind == "rows":
        for style in ("minimum", "mixed", "large_values", "more_rows"):
            try:
                yield f"rows_{style}", _small_rows(grammar.spec, style, max_bytes)
            except ValueError:
                continue
    elif kind == "word":
        yield from _small_words(grammar)
    elif kind == "graph":
        yield from _small_graphs(grammar)
    else:
        yield from _small_numeric(grammar, max_bytes)


def _numeric_points(low, high):
    if low > high:
        return ()
    upper_square = isqrt(max(0, high)) ** 2
    lower_root = isqrt(max(0, low))
    lower_square = (lower_root + (lower_root * lower_root < low)) ** 2
    near_low_power = 1 << max(0, abs(low).bit_length() - 1)
    near_high_power = 1 << max(0, abs(high).bit_length() - 1)
    centers = (
        0,
        2**31,
        -(2**31),
        2**32,
        2**53,
        2**63,
        -(2**63),
        upper_square,
        lower_square,
        near_high_power,
        -near_low_power,
        2,
        4,
    )
    points = (low, high, low + 1, high - 1, -1, 0, 1)
    return tuple(
        dict.fromkeys(
            value
            for value in chain(
                points, (c + delta for c in centers for delta in (-1, 0, 1))
            )
            if low <= value <= high
        )
    )


def _compact_array_size(spec, desired):
    low, high = spec["size"]
    count = spec.get("cases", (1, 1))[0]
    high = min(high, MAX_ITEMS, spec.get("total_size", high * count) // count)
    if spec.get("distinct"):
        high = min(high, spec["value"][1] - spec["value"][0] + 1)
    return (
        min(high, max(low, desired))
        if low <= high and 1 <= count <= MAX_ITEMS
        else None
    )


def _array_payload(spec, values):
    if spec.get("sorted"):
        values = sorted(values)
    body = f"{len(values)}\n" + " ".join(map(str, values)) + "\n"
    count = spec.get("cases", (1, 1))[0]
    return (f"{count}\n" + body * count if "cases" in spec else body).encode()


def _numeric_cases(grammar, max_bytes):
    spec = grammar.spec
    if spec["kind"] == "rows":
        for position in range(12):
            try:
                data = _small_rows(
                    spec, "minimum", max_bytes, numeric_position=position
                )
            except ValueError:
                continue
            yield f"rows_numeric_{position}", data
    elif spec["kind"] == "integer":
        points = _numeric_points(*spec["value"])
        if "cases" in spec:
            low, high = spec["cases"]
            cap = min(high, spec.get("total_size", high), 192)
            if low <= cap:
                for i in range(0, len(points), cap):
                    block = points[i : i + cap]
                    values = list(block) + [block[-1]] * max(0, low - len(block))
                    yield (
                        f"integer_thresholds_{i}",
                        (
                            f"{len(values)}\n" + "\n".join(map(str, values)) + "\n"
                        ).encode(),
                    )
        else:
            for point in points:
                yield f"integer_threshold_{point}", f"{point}\n".encode()
    elif spec["kind"] == "array":
        size = _compact_array_size(spec, 12)
        if not size:
            return
        points = _numeric_points(*spec["value"])
        if spec.get("distinct"):
            low = spec["value"][0]
            for i in range(0, len(points), size):
                chunk = points[i : i + size]
                pool = dict.fromkeys(chain(chunk, range(low, low + size)))
                yield (
                    f"array_distinct_thresholds_{i}",
                    _array_payload(spec, list(pool)[:size]),
                )
        else:
            for i in range(0, len(points), size):
                chunk = points[i : i + size]
                values = list(
                    islice(chain(chunk, (chunk[-1] for _ in range(size))), size)
                )
                yield f"array_thresholds_{i}", _array_payload(spec, values)


def _graph_payload(spec, size, edges):
    body = f"{size} {len(edges)}\n" + "".join(f"{a} {b}\n" for a, b in edges)
    count = spec.get("cases", (1, 1))[0]
    return (f"{count}\n" + body * count if "cases" in spec else body).encode()


def _structural_cases(grammar, statement):
    spec = grammar.spec
    kind = spec["kind"]
    if kind == "array" and not spec.get("distinct"):
        size = _compact_array_size(spec, 16)
        if not size:
            return
        low, high = spec["value"]
        if re.search(r"sort|сортир|разбиени", statement, re.IGNORECASE):
            lengths = (_compact_array_size(spec, n) for n in (3, 7, 8, 9, 15, 16, 17))
            for length in sorted(set(filter(None, lengths))):
                yield f"array_partition_{length}", _array_payload(spec, [low] * length)
        for name, pattern in (
            ("peaks", (high, low, low, high)),
            ("valley", (high, high, low, low, high)),
            ("alternating", (low, high)),
            ("one_outlier", (low,) * (size - 1) + (high,)),
            ("first_outlier", (high,) + (low,) * (size - 1)),
        ):
            yield (
                f"array_{name}",
                _array_payload(spec, [pattern[i % len(pattern)] for i in range(size)]),
            )
    elif kind == "word":
        count = spec.get("cases", (1, 1))[0]
        low, high = spec["size"]
        high = min(high, MAX_ITEMS, spec.get("total_size", high * count) // count)
        if low > high or count > MAX_ITEMS:
            return
        size = min(high, max(low, 9))
        first, last = spec["alphabet"][0], spec["alphabet"][-1]
        prefix = f"{count}\n" if "cases" in spec else ""
        half = "".join(first if i % 2 == 0 else last for i in range(size // 2))
        for name, word in (
            ("palindrome", half + first * (size % 2) + half[::-1]),
            (
                "middle_change",
                first * (size // 2) + last + first * (size - size // 2 - 1),
            ),
            ("two_runs", first * (size // 2) + last * (size - size // 2)),
        ):
            yield f"word_{name}", (prefix + (word + "\n") * count).encode()
    elif kind == "graph":
        count = spec.get("cases", (1, 1))[0]
        low, high = spec["size"]
        high = min(high, MAX_ITEMS, spec.get("total_size", high * count) // count)
        if low > high or count > MAX_ITEMS:
            return
        size = min(high, max(low, 6))
        path = [(i, i + 1) for i in range(1, size)]
        for name, edges in (
            ("cycle", [*path, (1, size)] if size > 2 else path),
            ("two_components", [e for e in path if e[0] != size // 2]),
            ("isolated_vertex", path[:-1]),
            ("reverse_labels", [(size + 1 - a, size + 1 - b) for a, b in path]),
        ):
            yield f"graph_{name}", _graph_payload(spec, size, edges)


def _word_maximum(spec, max_bytes):
    count = spec.get("cases", (1, 1))[0]
    low, high = spec["size"]
    high = min(high, spec.get("total_size", high * count) - (count - 1) * low)
    prefix = f"{count}\n".encode() if "cases" in spec else b""
    if high < low or len(prefix) + high + (count - 1) * low + count > max_bytes:
        return None
    letter = spec["alphabet"][-1].encode()
    return prefix + letter * high + b"\n" + (letter * low + b"\n") * (count - 1)


def _graph_maximum(spec, max_bytes):
    count = spec.get("cases", (1, 1))[0]
    low, high = spec["size"]
    minimum_edges, maximum_edges = spec["edges"]
    need = (1 + isqrt(1 + 8 * minimum_edges)) // 2
    if need * (need - 1) // 2 < minimum_edges:
        need += 1
    low = max(low, need)
    high = min(high, spec.get("total_size", high * count) - (count - 1) * low)
    connected = spec.get("connected", False)
    if connected:
        high = min(high, maximum_edges + 1)
    prefix = f"{count}\n".encode() if "cases" in spec else b""
    if high < low or len(prefix) + 4 * count + 4 * count * minimum_edges > max_bytes:
        return None
    output = bytearray(prefix)
    for i in range(count):
        size = high if i == 0 else low
        take = min(maximum_edges, size * (size - 1) // 2)
        header = f"{size} {take}\n".encode()
        if len(output) + len(header) + 4 * take > max_bytes:
            return None
        output.extend(header)
        if connected:
            path = ((v, v + 1) for v in range(1, size))
            others = ((u, v) for u in range(1, size) for v in range(u + 2, size + 1))
            edges = chain(path, others)
        else:
            edges = ((u, v) for u in range(1, size) for v in range(u + 1, size + 1))
        for a, b in islice(edges, take):
            row = f"{a} {b}\n".encode()
            if len(output) + len(row) > max_bytes:
                return None
            output.extend(row)
    return bytes(output)


def _maximum_case(grammar, max_bytes):
    spec = grammar.spec
    if spec["kind"] == "word":
        return _word_maximum(spec, max_bytes)
    if spec["kind"] == "graph":
        return _graph_maximum(spec, max_bytes)
    try:
        return boundary_input(grammar, "maximum")
    except ValueError:
        return None


def _large_shapes(grammar, max_bytes):
    spec = grammar.spec
    if spec["kind"] not in {"array", "word"}:
        return
    seed = _maximum_case(grammar, max_bytes)
    if not seed or len(seed) > max_bytes:
        return
    if "cases" in spec:
        count, seed = seed.split(b"\n", 1)
        prefix = count + b"\n"
    else:
        prefix = b""

    if spec["kind"] == "word":
        word, rest = seed.split(b"\n", 1)
        letters = tuple(dict.fromkeys(spec["alphabet"]))
        if len(word) < 2 or len(letters) < 2:
            return
        first, last = letters[0].encode(), letters[-1].encode()
        size = len(word)
        alternating = ((first + last) * ((size + 1) // 2))[:size]
        yield "maximum_word_alternating", prefix + alternating + b"\n" + rest
        yield (
            "maximum_word_changed_tail",
            prefix + first * (size - 1) + last + b"\n" + rest,
        )
        return

    size_text, _, rest = seed.split(b"\n", 2)
    size = int(size_text)
    if not 2 <= size <= 300_000:
        return
    low, high = spec["value"]
    if low == high:
        return
    spread = [low + i * (high - low) // (size - 1) for i in range(size)]
    prefix += size_text + b"\n"

    def payload(values):
        return prefix + " ".join(map(str, values)).encode() + b"\n" + rest

    yield "maximum_array_ascending", payload(spread)
    if not spec.get("sorted"):
        yield "maximum_array_descending", payload(reversed(spread))
    rng = random.Random(27)
    if spec.get("distinct"):
        rng.shuffle(spread)
    else:
        spread = [rng.randint(low, high) for _ in range(size)]
    if spec.get("sorted"):
        spread.sort()
    yield "maximum_array_varied", payload(spread)


def _sample_mutations(samples, max_bytes):
    eligible = [
        data for data in islice(samples, 3) if 0 < len(data) <= min(16384, max_bytes)
    ]
    originals = {tuple(data.split()) for data in eligible}
    for sample in eligible:
        tokens = list(re.finditer(rb"\S+", sample))
        if not tokens:
            continue
        first_positions = (
            *range(min(len(tokens), 10)),
            len(tokens) // 2,
            len(tokens) - 1,
        )
        for delta in (-1, 1, 0, 2):
            for position in dict.fromkeys(first_positions):
                match = tokens[position]
                token = match[0]
                if re.fullmatch(rb"-?[0-9]{1,35}", token):
                    value = int(token)
                    new = str(value + delta if delta != 0 else 0).encode()
                elif (
                    delta == -1
                    and len(token) > 1
                    and token.isascii()
                    and token.isalnum()
                ):
                    new = token[::-1]
                elif (
                    delta == 1
                    and len(token) > 1
                    and token.isascii()
                    and token.isalnum()
                ):
                    new = token[:1] * len(token)
                else:
                    continue
                if token == new:
                    continue
                mutated = sample[: match.start()] + new + sample[match.end() :]
                if tuple(mutated.split()) not in originals:
                    yield "sample_neighbor", mutated
        lines = sample.splitlines(keepends=True)
        for i in range(1, min(len(lines) - 1, 10)):
            if (
                lines[i].endswith(b"\n")
                and lines[i + 1].endswith(b"\n")
                and len(lines[i].split()) == len(lines[i + 1].split())
                and lines[i] != lines[i + 1]
            ):
                yield (
                    "sample_swap_rows",
                    b"".join(
                        chain(lines[:i], (lines[i + 1], lines[i]), lines[i + 2 :])
                    ),
                )


def tool_cases(
    grammar,
    name,
    *,
    max_bytes=EXPANDED_INPUT_BYTES,
    samples=(),
    statement="",
    seed=None,
):
    """Yield distinct bounded inputs; validator-only sample mutations require a checker."""
    if name not in PROBE_TOOLS:
        raise ValueError(f"Unknown deterministic tool: {name}")
    max_bytes = min(max_bytes, EXPANDED_INPUT_BYTES)
    if max_bytes < 1 or (grammar is None and name not in SAMPLE_TOOLS):
        return
    if name == "boundary_maximum":
        candidates = (("maximum", _maximum_case(grammar, max_bytes)),)
    elif name == "fibonacci_boundaries":
        candidates = fibonacci_cases(grammar, statement, max_bytes=max_bytes)
    elif name == "numeric_boundaries":
        candidates = _numeric_cases(grammar, max_bytes)
    elif name == "large_shapes":
        candidates = _large_shapes(grammar, max_bytes)
    elif name == "coupled_boundaries":
        candidates = interaction_cases(grammar, samples, statement, max_bytes=max_bytes)
    elif name == "planning_boundaries":
        candidates = schedule_and_knapsack_cases(
            grammar, samples, statement, max_bytes=max_bytes
        )
    elif name == "segment_boundaries":
        candidates = segment_cases(grammar, statement, max_bytes=max_bytes)
    elif name == "polygon_boundaries":
        candidates = polygon_cases(grammar, samples, statement, max_bytes=max_bytes)
    elif name == "counted_maximum":
        candidates = counted_cases(grammar, samples, statement, max_bytes=max_bytes)
    elif name == "math_stress":
        candidates = exhaustive_cases(grammar, statement, max_bytes=max_bytes)
    elif name == "weighted_paths":
        candidates = weighted_path_cases(grammar, statement, max_bytes=max_bytes)
    elif name == "tree_quota":
        candidates = tree_quota_cases(grammar, statement, max_bytes=max_bytes)
    elif name == "modular_multiplicity":
        candidates = multiplicity_cases(grammar, statement, max_bytes=max_bytes)
    elif name == "structured_sequences":
        candidates = structured_cases(grammar, statement, max_bytes=max_bytes)
    elif name == "structural_shapes":
        candidates = _structural_cases(grammar, statement)
    elif name == "string_equality":
        candidates = string_equality_cases(
            grammar, samples, statement, max_bytes=max_bytes
        )
    elif name == "operation_sequences":
        candidates = operation_sequence_cases(
            grammar, samples, statement, max_bytes=max_bytes
        )
    elif name == "sample_neighbors":
        candidates = _sample_mutations(samples, max_bytes)
    elif name == "sample_scale":
        candidates = scale_cases(grammar, samples, statement, max_bytes=max_bytes)
    elif name == "colored_tree":
        candidates = tree_cases(grammar, samples, statement, max_bytes=max_bytes)
    elif name == "geometry_shapes":
        candidates = geometry_small_cases(
            grammar, samples, statement, max_bytes=max_bytes
        )
    elif name == "geometry_maximum":
        candidates = geometry_max_cases(
            grammar, samples, statement, max_bytes=max_bytes
        )
    elif name == "xor_seeded_ties":
        candidates = seeded_xor_cases(grammar, statement, seed, max_bytes=max_bytes)
    elif name == "xor_prefixes":
        candidates = xor_prefix_cases(grammar, statement, max_bytes=max_bytes)
    else:
        candidates = _small_edge_cases(grammar, max_bytes)

    seen = set()
    for strategy, data in candidates:
        if (
            data
            and len(data) <= max_bytes
            and data not in seen
            and (grammar is None or grammar.valid(data, expanded=True))
        ):
            seen.add(data)
            yield strategy, data
            if len(seen) >= 32:
                return


def _interleave(*streams):
    return (probe for group in zip_longest(*streams) for probe in group if probe)


def deterministic_cases(
    grammar,
    *,
    limit=6,
    max_bytes=EXPANDED_INPUT_BYTES,
    samples=(),
    statement="",
    seeds=(),
):
    """Use exact bounds early and prioritize probes that match the problem shape."""
    if limit < 1:
        return

    def cases(name, seed=None):
        return tool_cases(
            grammar,
            name,
            max_bytes=max_bytes,
            samples=samples,
            statement=statement,
            seed=seed,
        )

    small = cases("small_edge_cases")
    focused = _interleave(
        cases("structured_sequences"),
        cases("operation_sequences"),
        cases("math_stress"),
        cases("colored_tree"),
        cases("geometry_shapes"),
        cases("planning_boundaries"),
        cases("polygon_boundaries"),
        cases("fibonacci_boundaries"),
    )
    scale = cases("sample_scale")
    counted = cases("counted_maximum")
    structural = cases("structural_shapes")
    strings = cases("string_equality")
    xor = cases("xor_prefixes")
    remaining = _interleave(
        cases("sample_neighbors"),
        scale,
        counted,
        xor,
        cases("numeric_boundaries"),
        cases("coupled_boundaries"),
        structural,
        strings,
        cases("large_shapes"),
        small,
        focused,
    )
    seen = set()
    for strategy, data in chain(
        islice(cases("segment_boundaries"), 5),
        islice(cases("weighted_paths"), 5),
        islice(cases("modular_multiplicity"), 4),
        islice(cases("tree_quota"), 12),
        islice(small, 2),
        cases("boundary_maximum"),
        cases("geometry_maximum"),
        islice(scale, 1),
        islice(counted, 1),
        islice(xor, 1),
        islice(strings, 2),
        islice(structural, 3),
        chain.from_iterable(
            cases("xor_seeded_ties", seed) for seed in islice(seeds, 2)
        ),
        islice(focused, 24),
        remaining,
    ):
        if data in seen:
            continue
        seen.add(data)
        yield strategy, data
        if len(seen) == limit:
            return
