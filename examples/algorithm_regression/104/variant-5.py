def run_ledger(values, operations):
    answers = []
    for kind, a, b, delta in operations:
        lower, upper = sorted((a, b))
        if kind == 1:
            for index in range(lower - 1, upper):
                values[index] += max(delta, 0)
        else:
            answers.append(sum(values[lower - 1 : upper]))
    return answers


n, q = map(int, input().split())
values = list(map(int, input().split()))
operations = [tuple(map(int, input().split())) for _ in range(q)]
for answer in run_ledger(values, operations):
    print(answer)
