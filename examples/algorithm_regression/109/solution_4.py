def maximum_path(values):
    before_previous, previous = 0, values[0]
    for value in values[1:]:
        current = max(previous, value + max(0, before_previous))
        before_previous, previous = previous, current
    return max(0, previous)


def maximum_cycle(values):
    if len(values) == 1:
        return values[0]
    return max(maximum_path(values[:-1]), maximum_path(values[1:]))


if __name__ == "__main__":
    input()
    print(maximum_cycle(list(map(int, input().split()))))
