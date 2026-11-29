def optimize(weights, values, picks, capacity):
    table = [[None] * (capacity + 1) for _ in range(picks + 1)]
    table[0][0] = 0
    for weight, value in zip(weights, values):
        for count in range(picks, 0, -1):
            for used in range(capacity, weight - 1, -1):
                previous = table[count - 1][used - weight]
                if previous is None or previous < 0:
                    continue
                combined = previous + value
                old = table[count][used]
                if old is None or combined > old:
                    table[count][used] = combined
    answers = [score for score in table[picks] if score is not None]
    return max(answers) if answers else "IMPOSSIBLE"


n, p, limit = map(int, input().split())
weights = list(map(int, input().split()))
values = list(map(int, input().split()))
print(optimize(weights, values, p, limit))
