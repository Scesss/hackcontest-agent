def maximum_path(values):
    previous = values[0]
    for value in values[1:]:
        previous = max(previous, value + max(0, previous))
    return previous


def maximum_cycle(values):
    if len(values) == 1:
        return values[0]
    return max(maximum_path(values[:-1]), maximum_path(values[1:]))


if __name__ == "__main__":
    input()
    print(maximum_cycle(list(map(int, input().split()))))
