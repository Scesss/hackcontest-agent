MOD = 1_000_000_007


class SegmentTree:
    def __init__(self, values):
        self.total = [0] * (4 * len(values))
        self.factor = [1] * len(self.total)
        self.offset = [0] * len(self.total)
        self.build(1, 1, len(values), values)

    def build(self, node, lo, hi, values):
        if lo == hi:
            self.total[node] = values[lo - 1]
            return
        mid = (lo + hi) // 2
        self.build(node * 2, lo, mid, values)
        self.build(node * 2 + 1, mid + 1, hi, values)
        self.pull(node)

    def pull(self, node):
        self.total[node] = (self.total[2 * node] + self.total[2 * node + 1]) % MOD

    def apply(self, node, length, a, b):
        self.total[node] = (a * self.total[node] + b * length) % MOD
        self.offset[node] = (self.offset[node] + self.factor[node] * b) % MOD
        self.factor[node] = a * self.factor[node] % MOD

    def push(self, node, lo, mid, hi):
        a, b = self.factor[node], self.offset[node]
        if (a, b) == (1, 0):
            return
        self.apply(node * 2, mid - lo + 1, a, b)
        self.apply(node * 2 + 1, hi - mid, a, b)
        self.factor[node], self.offset[node] = 1, 0

    def update(self, node, lo, hi, left, right, a, b):
        if left <= lo and hi <= right:
            self.apply(node, hi - lo + 1, a, b)
            return
        mid = (lo + hi) // 2
        self.push(node, lo, mid, hi)
        if left <= mid:
            self.update(node * 2, lo, mid, left, right, a, b)
        if mid < right:
            self.update(node * 2 + 1, mid + 1, hi, left, right, a, b)
        self.pull(node)

    def query(self, node, lo, hi, left, right):
        if left <= lo and hi <= right:
            return self.total[node]
        mid = (lo + hi) // 2
        self.push(node, lo, mid, hi)
        answer = 0
        if left <= mid:
            answer += self.query(node * 2, lo, mid, left, right)
        if mid < right:
            answer += self.query(node * 2 + 1, mid + 1, hi, left, right)
        return answer % MOD


def solve(values, operations):
    tree = SegmentTree(values)
    for kind, left, right, a, b in operations:
        if kind == 0:
            tree.update(1, 1, len(values), left, right, a, b)
        else:
            yield tree.query(1, 1, len(values), left, right)


if __name__ == "__main__":
    _, q = map(int, input().split())
    values = list(map(int, input().split()))
    for result in solve(values, (tuple(map(int, input().split())) for _ in range(q))):
        print(result)
