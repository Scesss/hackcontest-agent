"""Bounded input grammars for testing mathematical correctness."""

import itertools
import random
from dataclasses import dataclass

from .rows import sections, valid_rows

STYLES = ("minimum", "maximum", "zero", "mixed", "ascending", "descending", "random")
MAX_ITEMS = 64
INPUT_BYTES = 64 * 1024
EXPANDED_INPUT_BYTES = 4 * 1024 * 1024


def bounds(pair):
    if (
        not isinstance(pair, list)
        or len(pair) != 2
        or not all(type(x) is int for x in pair)
    ):
        raise ValueError("Expected an inclusive pair of integers")
    if pair[0] > pair[1] or any(abs(x) > 10**30 for x in pair):
        raise ValueError("Invalid interval")
    return tuple(pair)


@dataclass
class Grammar:
    spec: dict

    def __post_init__(self):
        kind = self.spec.get("kind")
        if kind == "rows":
            if self.spec.keys() != {"kind", "sections"}:
                raise ValueError("Unknown rows constraint")
            sections(self.spec)
            return
        common = {"kind", "cases", "total_size"}
        options = {
            "integer": {"value"},
            "array": {"size", "value", "distinct", "sorted"},
            "word": {"size", "alphabet"},
            "graph": {"size", "edges", "connected"},
        }
        if kind not in options or self.spec.keys() - common - options[kind]:
            raise ValueError("Unsupported format or constraint")
        if "cases" in self.spec and bounds(self.spec["cases"])[0] < 1:
            raise ValueError("Invalid number of cases")
        if "total_size" in self.spec and (
            type(self.spec["total_size"]) is not int or self.spec["total_size"] < 0
        ):
            raise ValueError("Invalid total size")
        for key in ("connected", "distinct", "sorted"):
            if key in self.spec and type(self.spec[key]) is not bool:
                raise ValueError(f"{key} must be boolean")
        for key in options[kind] & {"size", "edges", "value"}:
            low, _ = bounds(self.spec.get(key))
            if key != "value" and low < int(
                kind in {"word", "graph"} and key == "size"
            ):
                raise ValueError(f"Invalid {key}")
        if kind == "word":
            alphabet = self.spec.get("alphabet")
            if (
                not isinstance(alphabet, str)
                or not alphabet
                or not alphabet.isascii()
                or not alphabet.isalnum()
            ):
                raise ValueError("word requires an explicit alphanumeric alphabet")

    def valid(self, data, *, expanded=False):
        max_bytes = EXPANDED_INPUT_BYTES if expanded else INPUT_BYTES
        if not data or len(data) > max_bytes:
            return False
        if self.spec["kind"] == "rows":
            return valid_rows(
                self.spec["sections"], data, max_items=len(data) if expanded else 512
            )
        tokens = iter(data.split())
        spec = self.spec
        max_items = len(data) if expanded else MAX_ITEMS

        def integer(interval):
            raw = next(tokens)
            if len(raw) > 35 or not raw.removeprefix(b"-").isdigit():
                raise ValueError
            value = int(raw)
            if not interval[0] <= value <= interval[1]:
                raise ValueError
            return value

        def root(parent, vertex):
            while vertex in parent:
                ancestor = parent[vertex]
                if ancestor in parent:
                    parent[vertex] = parent[ancestor]
                vertex = ancestor
            return vertex

        try:
            count = integer(spec["cases"]) if "cases" in spec else 1
            if count > max_items:
                return False
            total = 0
            for _ in range(count):
                kind = spec["kind"]
                if kind == "integer":
                    integer(spec["value"])
                    size = 1
                elif kind == "word":
                    word = next(tokens).decode("ascii")
                    size = len(word)
                    if not spec["size"][0] <= size <= spec["size"][1] or set(
                        word
                    ) - set(spec["alphabet"]):
                        return False
                else:
                    size = integer(spec["size"])
                    if size > max_items and (kind == "array" or not expanded):
                        return False
                    if kind == "array":
                        values = [integer(spec["value"]) for _ in range(size)]
                        if spec.get("distinct") and len(set(values)) != size:
                            return False
                        if spec.get("sorted") and values != sorted(values):
                            return False
                    else:
                        edge_count = integer(spec["edges"])
                        if edge_count > size * (size - 1) // 2:
                            return False
                        connected = spec.get("connected", False)
                        if connected and edge_count < size - 1:
                            return False
                        parent = {}
                        components = size
                        seen = set()

                        for _ in range(edge_count):
                            u, v = sorted((integer((1, size)), integer((1, size))))
                            if u == v or (u, v) in seen:
                                return False
                            seen.add((u, v))
                            if connected:
                                left, right = root(parent, u), root(parent, v)
                                if left != right:
                                    parent[max(left, right)] = min(left, right)
                                    components -= 1
                        if connected and components != 1:
                            return False
                total += size
            return total <= spec.get("total_size", total) and next(tokens, None) is None
        except (StopIteration, ValueError, UnicodeError):
            return False

    def case(self, size, style, seed, cases=None):
        if style not in STYLES or type(size) is not int or not 0 <= size <= MAX_ITEMS:
            return None
        spec = self.spec
        if spec["kind"] == "rows":
            return None
        rng = random.Random(seed)
        kind = spec["kind"]
        count = (spec["cases"][0] if cases is None else cases) if "cases" in spec else 1
        if not 1 <= count <= MAX_ITEMS:
            return None
        rows = [str(count)] if "cases" in spec else []
        for _ in range(count):
            if kind == "word":
                letters = spec["alphabet"]
                rows.append(
                    "".join(
                        rng.choice(letters)
                        if style == "random"
                        else letters[
                            (i if style == "mixed" else int(style == "maximum") * -1)
                            % len(letters)
                        ]
                        for i in range(size)
                    )
                )
            elif kind == "graph":
                edges = list(itertools.combinations(range(1, size + 1), 2))
                if style == "random":
                    rng.shuffle(edges)
                low, high = spec["edges"]
                take = (
                    min(len(edges), high)
                    if style == "maximum"
                    else max(low, size - 1 if spec.get("connected") else 0)
                )
                rows.append(f"{size} {take}")
                rows.extend(f"{a} {b}" for a, b in edges[:take])
            else:
                low, high = spec["value"]
                zero = max(low, min(high, 0))
                n = size if kind == "array" else 1
                values = []
                for i in range(n):
                    if style == "random":
                        value = rng.randint(low, high)
                    elif style in {"ascending", "descending"}:
                        value = (
                            min(low + i, high)
                            if style == "ascending"
                            else max(high - i, low)
                        )
                    else:
                        value = {
                            "minimum": low,
                            "maximum": high,
                            "zero": zero,
                            "mixed": (low, high, zero)[i % 3],
                        }[style]
                    values.append(value)
                if kind == "array":
                    rows.append(str(n))
                rows.append(" ".join(map(str, values)))
        data = ("\n".join(rows) + "\n").encode()
        return data if self.valid(data) else None

    def literal(self, values):
        if (
            not isinstance(values, list)
            or len(values) > MAX_ITEMS
            or not all(type(x) is int for x in values)
        ):
            return None
        kind = self.spec["kind"]
        if kind not in {"array", "integer"}:
            return None
        lines = ["1"] if "cases" in self.spec else []
        if kind == "array":
            lines.append(str(len(values)))
        lines.append(" ".join(map(str, values)))
        data = ("\n".join(lines) + "\n").encode()
        return data if self.valid(data) else None

    def suite(self, seed, budget):
        if self.spec["kind"] == "rows":
            return
        spec = self.spec
        low, high = spec.get("size", (1, 1))
        sizes = tuple(
            dict.fromkeys(
                n
                for n in (low, low + 1, 3, min(high, 12))
                if low <= n <= min(MAX_ITEMS, high)
            )
        )
        seen = set()

        def fresh(data):
            if data is None or data in seen:
                return False
            seen.add(data)
            return True

        for style, size in itertools.product(STYLES, sizes):
            data = self.case(size, style, seed)
            if fresh(data):
                yield data
                if len(seen) >= budget:
                    return
        if spec["kind"] == "array" and "cases" not in spec:
            a, b = spec["value"]
            alphabet = sorted({max(a, min(b, x)) for x in (-1, 0, 1)})
            for size in range(max(low, 1), min(high, 4) + 1):
                for values in itertools.product(alphabet, repeat=size):
                    data = (f"{size}\n" + " ".join(map(str, values)) + "\n").encode()
                    if self.valid(data) and fresh(data):
                        yield data
                        if len(seen) >= budget:
                            return
        for i in range(budget):
            if not sizes:
                return
            n = sizes[i % len(sizes)]
            cases = spec.get("cases", (1, 1))
            data = self.case(n, "random", seed + i, min(cases[1], cases[0] + i % 3))
            if fresh(data):
                yield data
                if len(seen) >= budget:
                    return
