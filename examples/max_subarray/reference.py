import sys


def main() -> None:
    _, *values = map(int, sys.stdin.buffer.read().split())
    best = max(
        sum(values[start:stop])
        for start in range(len(values))
        for stop in range(start + 1, len(values) + 1)
    )
    print(best)


if __name__ == "__main__":
    main()
