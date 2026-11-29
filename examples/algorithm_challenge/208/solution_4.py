from math import gcd


def vector(a, b):
    return b[0] - a[0], b[1] - a[1]


def cross(u, v):
    return u[0] * v[1] - u[1] * v[0]


def contains(a, b, p):
    return cross(vector(a, b), vector(a, p)) == 0 and all(
        min(a[i], b[i]) <= p[i] <= max(a[i], b[i]) for i in range(2)
    )


def lattice_count(a, b, c, d):
    if a == b:
        return int(contains(c, d, a))
    if c == d:
        return int(contains(a, b, c))
    r, s = vector(a, b), vector(c, d)
    offset = vector(a, c)
    denominator = cross(r, s)
    if denominator == 0:
        if cross(offset, r):
            return 0
        left, right = max(min(a, b), min(c, d)), min(max(a, b), max(c, d))
        if left > right:
            return 0
        dx, dy = vector(left, right)
        return gcd(abs(dx), abs(dy)) + 1
    t, u = cross(offset, s), cross(offset, r)
    if denominator < 0:
        denominator, t, u = -denominator, -t, -u
    if not (0 <= t <= denominator and 0 <= u <= denominator):
        return 0
    numerator_x = (a[0] + r[0] * (t // denominator)) * denominator
    numerator_y = a[1] * denominator + r[1] * t
    return int(numerator_x % denominator == 0 and numerator_y % denominator == 0)


def segment():
    x, y, u, v = map(int, input().split())
    return (x, y), (u, v)


if __name__ == "__main__":
    print(lattice_count(*segment(), *segment()))
