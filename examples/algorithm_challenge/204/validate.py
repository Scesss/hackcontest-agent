import sys


def valid(lines):
    try:
        n, q = map(int, lines[0].split())
        if not 1 <= n <= 150 or not 1 <= q <= 300 or len(lines) != q + 3:
            return False
        parent = list(map(int, lines[1].split()))
        weights = list(map(int, lines[2].split()))
        if len(parent) != n or parent[0] != 0 or len(weights) != n:
            return False
        if any(not 1 <= p < i for i, p in enumerate(parent[1:], 2)):
            return False
        if any(not -1000 <= val <= 1000 for val in weights):
            return False
        for line in lines[3:]:
            kind, vertex, value = map(int, line.split())
            if not 1 <= kind <= 3 or not 1 <= vertex <= n or not -1000 <= value <= 1000:
                return False
    except (ValueError, IndexError):
        return False
    return True


sys.exit(0 if valid(sys.stdin.read().splitlines()) else 1)
