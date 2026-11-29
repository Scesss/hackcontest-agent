def orientation(a, b, p):
    area = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    return (area > 0) - (area < 0)


def contains(a, b, p):
    return all(min(a[i], b[i]) <= p[i] <= max(a[i], b[i]) for i in (0, 1))


def intersects(a, b, c, d):
    first, second = orientation(a, b, c), orientation(a, b, d)
    third, fourth = orientation(c, d, a), orientation(c, d, b)
    if 0 in (first, second, third, fourth):
        return False
    if first == 0 and contains(a, b, c):
        return True
    if second == 0 and contains(a, b, d):
        return True
    if third == 0 and contains(c, d, a):
        return True
    if fourth == 0 and contains(c, d, b):
        return True
    return first * second < 0 and third * fourth < 0


def segment():
    x1, y1, x2, y2 = map(int, input().split())
    return (x1, y1), (x2, y2)


if __name__ == "__main__":
    print("YES" if intersects(*segment(), *segment()) else "NO")
