def minimum_rate(piles, hours):
    left, right = 1, max(1, max(piles) - 1)
    while left < right:
        rate = (left + right) // 2
        used = sum((pile + rate - 1) // rate for pile in piles)
        if used <= hours:
            right = rate
        else:
            left = rate + 1
    return left


if __name__ == "__main__":
    _, hours = map(int, input().split())
    piles = list(map(int, input().split()))
    print(minimum_rate(piles, hours))
