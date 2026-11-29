import sys


def valid(lines):
    try:
        n, pairs = map(int, lines[0].split())
        parents = list(map(int, lines[1].split()))
        weights = list(map(int, lines[2].split()))
    except (ValueError, IndexError):
        return False
    return (
        len(lines) == 3
        and 1 <= n <= 350
        and 0 <= pairs <= min(70, n // 2)
        and len(parents) == n
        and parents[0] == 0
        and all(1 <= parent < vertex for vertex, parent in enumerate(parents[1:], 2))
        and len(weights) == n
        and all(-(10**6) <= weight <= 10**6 for weight in weights)
    )


sys.exit(0 if valid(sys.stdin.buffer.read().splitlines()) else 1)
