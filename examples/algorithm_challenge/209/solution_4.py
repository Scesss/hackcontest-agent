def maximum_sum(values, k):
    unavailable = -(10**30)
    best = [0] + [unavailable] * k
    ending = [unavailable] * (k + 1)
    for value in values:
        previous = best.copy()
        previous_end = ending.copy()
        for count in range(1, k + 1):
            ending[count] = max(
                ending[count] + value,
                (previous_end[count - 1] if count > 1 else previous[0]) + value,
            )
            best[count] = max(best[count], ending[count])
    return best[k]


if __name__ == "__main__":
    _, k = map(int, input().split())
    print(maximum_sum(list(map(int, input().split())), k))
