import sys

UNREACHABLE = -(10**30)


def convolve(left, right, limit):
    size = min(limit, len(left) + len(right) - 2) + 1
    merged = [UNREACHABLE] * size
    for i, first in enumerate(left):
        if first == UNREACHABLE:
            continue
        for j in range(min(len(right), size - i)):
            second = right[j]
            if second != UNREACHABLE:
                merged[i + j] = max(merged[i + j], first + second)
    return merged


def either(*states):
    return [max(values) for values in zip(*states, strict=True)]


def solve(parents, weights, pairs):
    limit = 2 * pairs
    children = [[] for _ in parents]
    for vertex, parent in enumerate(parents[1:], 1):
        children[parent - 1].append(vertex)

    states = [None] * len(parents)
    for vertex in reversed(range(len(parents))):
        off = [0, UNREACHABLE] if limit else [0]
        needs_parent = [UNREACHABLE, weights[vertex]] if limit else [UNREACHABLE]
        paired = [UNREACHABLE] * len(off)
        preferred = max(children[vertex], key=weights.__getitem__, default=None)
        for child in children[vertex]:
            child_off, child_needs_parent, child_paired = states[child]
            next_off = convolve(off, either(child_off, child_paired), limit)
            next_needs_parent = convolve(needs_parent, child_off, limit)
            next_paired = convolve(paired, child_off, limit)
            if child == preferred:
                next_paired = either(
                    next_paired,
                    convolve(needs_parent, child_needs_parent, limit),
                )
            off, needs_parent, paired = next_off, next_needs_parent, next_paired
        states[vertex] = off, needs_parent, paired

    off, needs_parent, paired = states[0]
    answer = max(off[limit], paired[limit])
    return "IMPOSSIBLE" if answer == UNREACHABLE else str(answer)


def main():
    read = sys.stdin.buffer.readline
    _, pairs = map(int, read().split())
    parents = list(map(int, read().split()))
    weights = list(map(int, read().split()))
    print(solve(parents, weights, pairs))


if __name__ == "__main__":
    main()
