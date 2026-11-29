"""Build legal arrays from controlled prefix XORs."""

import re
from bisect import bisect_left
from itertools import chain, pairwise, repeat

from .inputs import EXPANDED_INPUT_BYTES, MAX_ITEMS

XOR_TASK = re.compile(r"\b(?:xor|исключающ\w+\s+или)\b", re.IGNORECASE)
_MAX_ARRAY_SIZE = 200_000


def xor_prefix_cases(grammar, statement, *, max_bytes):
    """Yield named arrays whose largest XOR masks occur only on singletons."""
    spec = grammar.spec
    if (
        spec["kind"] != "array"
        or spec.get("sorted")
        or spec.get("distinct")
        or not XOR_TASK.search(statement)
    ):
        return
    low, high = spec["value"]
    if low < 0 or high < 7:
        return
    width = (high + 1).bit_length() - 1
    mask = (1 << width) - 1
    minimum, maximum = spec["size"]
    cases = spec.get("cases", (1, 1))[0]
    if cases > MAX_ITEMS:
        return
    fillers = cases - 1
    header = f"{cases}\n" if "cases" in spec else ""
    filler_bytes = len(str(minimum)) + 1 + max(1, minimum * (len(str(low)) + 1))
    available = (
        min(max_bytes, EXPANDED_INPUT_BYTES) - len(header) - fillers * filler_bytes
    )
    size = min(
        maximum,
        _MAX_ARRAY_SIZE,
        spec.get("total_size", maximum * cases) - fillers * minimum,
        (available - len(str(maximum)) - 1) // (len(str(mask)) + 1),
    )
    if size < max(2, minimum):
        return
    filler = ""
    if fillers:
        filler = f"{minimum}\n" + " ".join(repeat(str(low), minimum)) + "\n"

    def encode(values, count):
        body = " ".join(map(str, values))
        return (header + f"{count}\n" + body + "\n" + filler * fillers).encode()

    # Every complementary pair of prefixes is consecutive, so their full XOR
    # occurs only as a single array element.
    full_size = min(size, mask)
    if full_size >= max(2, minimum) and low <= 1 << (width - 1):
        prefixes = (i // 2 ^ (mask if i % 2 else 0) for i in range(full_size + 1))
        data = encode((a ^ b for a, b in pairwise(prefixes)), full_size)
        if grammar.valid(data, expanded=True):
            yield "xor_complementary_prefixes", data

    # Keep the complement property in the upper bits. Vary the lower bits so
    # maxima are distinct and ordered, independently of how ties are broken.
    low_bits = (width - 1) // 2
    low_mask = (1 << low_bits) - 1
    if low > low_mask:
        return
    upper_mask = mask ^ low_mask
    pivots = min(1 << low_bits, (1 << (width - low_bits - 1)) - 1, size // 2)
    if pivots < 2:
        return
    transitions = []
    prefix = 0
    for i in range(1, pivots + 1):
        next_prefix = i << low_bits
        transitions.extend((prefix ^ next_prefix, upper_mask | (i - 1)))
        prefix = next_prefix ^ upper_mask
    data = encode(chain(repeat(low, size - len(transitions)), transitions), size)
    if grammar.valid(data, expanded=True):
        yield "xor_distinct_prefix_pivots", data

    if low == 0 and width >= 5 and size >= 8:
        # Keep identical low bits in many different prefixes. The first
        # element makes the global maximum distinct from the middle pivot,
        # and the two transitions at the pivot preserve a length-two answer.
        high_bit = 1 << (width - 1)
        middle_bits = high_bit - 8
        pivot = size // 2
        prefixes = chain(
            (0, high_bit | 5),
            (high_bit | ((i << 3) & middle_bits) | 1 for i in range(2, pivot - 1)),
            (high_bit, 3),
            (((i << 3) & middle_bits) | 1 for i in range(pivot + 1, size + 1)),
        )
        data = encode((a ^ b for a, b in pairwise(prefixes)), size)
        if grammar.valid(data, expanded=True):
            yield "xor_masked_trie", data

    if low == 0 and size >= max(minimum, 256):
        # The first value is the unique maximum. Its low bit is restored
        # only when the second 1 is included at the other end of the range.
        length = min(size, max(minimum, 16384))
        data = encode(chain((mask, 1), repeat(0, length - 3), (1,)), length)
        if grammar.valid(data, expanded=True):
            yield "xor_long_cancellation", data


SEED_PATTERN = re.compile(r"\bmt19937\s+(\w+)\s*[({]\s*([0-9]{1,10})\s*[)}]")


def source_seed(source):
    seeds = {
        int(seed)
        for generator, seed in SEED_PATTERN.findall(source)
        if int(seed) < 1 << 32
        and re.search(
            r"(?:\(\s*int\s*\)\s*|static_cast<int>\s*\(\s*)"
            + re.escape(generator)
            + r"\s*\(",
            source,
        )
    }
    return next(iter(seeds)) if len(seeds) == 1 else None


def _mt_priorities(seed, count):
    mask = (1 << 32) - 1
    state = [seed]
    for i in range(1, 624):
        previous = state[-1]
        state.append((1812433253 * (previous ^ (previous >> 30)) + i) & mask)
    for i in range(count):
        index = i % 624
        if index == 0:
            for j in range(624):
                mixed = (state[j] & (1 << 31)) | (
                    state[(j + 1) % 624] & ((1 << 31) - 1)
                )
                twisted = (mixed >> 1) ^ (0x9908B0DF if mixed & 1 else 0)
                state[j] = state[(j + 397) % 624] ^ twisted
        result = state[index]
        result ^= result >> 11
        result ^= (result << 7) & 0x9D2C5680
        result ^= (result << 15) & 0xEFC60000
        result ^= result >> 18
        yield result if result < 1 << 31 else result - (1 << 32)


def _increasing_positions(priorities, positions):
    tails = []
    indexes = []
    predecessors = {}
    for position in positions:
        value = priorities[position]
        rank = bisect_left(tails, value)
        predecessors[position] = indexes[rank - 1] if rank else None
        if rank == len(tails):
            tails.append(value)
            indexes.append(position)
        else:
            tails[rank] = value
            indexes[rank] = position
    chain = []
    position = indexes[-1] if indexes else None
    while position is not None:
        chain.append(position)
        position = predecessors[position]
    return reversed(chain)


def seeded_xor_cases(grammar, statement, seed, *, max_bytes):
    """Exercise long runs of value-first pivots with signed MT19937 tie priorities."""
    spec = grammar.spec
    if (
        type(seed) is not int
        or not 0 <= seed < 1 << 32
        or spec["kind"] != "array"
        or spec["value"][0] != 0
        or spec.get("sorted")
        or spec.get("distinct")
        or not XOR_TASK.search(statement)
    ):
        return
    width = (spec["value"][1] + 1).bit_length() - 1
    if width < 10:
        return
    minimum, maximum = spec["size"]
    minimum = max(2, minimum)
    cases = spec.get("cases", (1, 1))[0]
    if cases != 1:
        return
    header = "1\n" if "cases" in spec else ""
    max_bytes = min(max_bytes, EXPANDED_INPUT_BYTES)
    size = min(
        maximum,
        _MAX_ARRAY_SIZE,
        spec.get("total_size", maximum),
        (max_bytes - len(header) - len(str(maximum)) - 1)
        // (len(str(spec["value"][1])) + 1),
    )
    if size < max(64, minimum):
        return

    low_bits = 4
    group_count = 1 << low_bits
    full = (1 << width) - 1
    upper_mask = full ^ (group_count - 1)
    capacity = (1 << (width - low_bits - 1)) - 1
    priorities = list(_mt_priorities(seed, size))
    prefixes = [0] * (size + 1)
    used = 0
    for group in range(group_count):
        start, end = size * group // group_count, size * (group + 1) // group_count
        for position in _increasing_positions(priorities, range(start + 1, end - 1, 3)):
            if used == capacity:
                break
            used += 1
            before = used << low_bits
            prefixes[position] = before
            prefixes[position + 1] = before ^ (upper_mask | group)
        if used == capacity:
            break
    if used < 2:
        return
    body = " ".join(str(a ^ b) for a, b in pairwise(prefixes))
    data = (header + f"{size}\n" + body + "\n").encode()
    if len(data) <= max_bytes and grammar.valid(data, expanded=True):
        yield "xor_seeded_ties", data
