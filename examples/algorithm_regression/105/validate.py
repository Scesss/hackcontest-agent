import sys


def valid(lines):
    try:
        n, q = map(int, lines[0].split())
        parents = list(map(int, lines[1].split()))
        if not (1 <= n <= 200 and 1 <= q <= 200 and len(lines) == q + 2):
            return False
        if len(parents) != n or parents[0] != 0:
            return False
        if any(
            not 1 <= parent < vertex for vertex, parent in enumerate(parents[1:], 2)
        ):
            return False
        for line in lines[2:]:
            a, b = map(int, line.split())
            if not 1 <= a <= n or not 1 <= b <= n:
                return False
    except (ValueError, IndexError):
        return False
    return True


sys.exit(0 if valid(sys.stdin.read().splitlines()) else 1)
