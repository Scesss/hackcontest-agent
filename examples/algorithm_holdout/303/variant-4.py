from bisect import bisect_right

MOD = 1_000_000_007
UNREACHABLE = -(10**30)


def merge(left, right):
    if left[0] > right[0]:
        return left
    if right[0] > left[0]:
        return right
    return left[0], (left[1] + right[1]) % MOD


def optimize(jobs, count):
    ordered = sorted(
        (start + duration, start, value) for start, duration, value in set(jobs)
    )
    ends = [end for end, _, _ in ordered]
    table = [[(0, 1)] + [(UNREACHABLE, 0)] * count]
    for position, (_, start, value) in enumerate(ordered):
        compatible = bisect_right(ends, start, hi=position)
        skip = table[-1]
        pick = table[compatible]
        current = [(0, 1)]
        for selected in range(1, count + 1):
            score, ways = pick[selected - 1]
            take = (score + value, ways) if score != UNREACHABLE else (UNREACHABLE, 0)
            current.append(merge(skip[selected], take))
        table.append(current)
    return table[-1][count]


if __name__ == "__main__":
    n, k = map(int, input().split())
    score, ways = optimize([tuple(map(int, input().split())) for _ in range(n)], k)
    if score == UNREACHABLE:
        print("IMPOSSIBLE")
    else:
        print(score, ways)
