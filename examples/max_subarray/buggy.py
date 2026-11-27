import sys


def main() -> None:
    _, *values = map(int, sys.stdin.buffer.read().split())
    best = current = 0
    for value in values:
        current = max(0, current + value)
        best = max(best, current)
    print(best)


if __name__ == "__main__":
    main()
