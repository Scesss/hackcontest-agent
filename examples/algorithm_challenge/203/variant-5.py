class RangeEditor:
    def __init__(self, values):
        self.size = len(values)
        width = 4 * self.size
        self.minimum = [0] * width
        self.pending_set = [None] * width
        self.pending_add = [0] * width
        self.build(1, 0, self.size - 1, values)

    def build(self, node, left, right, values):
        if left == right:
            self.minimum[node] = values[left]
            return
        middle = (left + right) // 2
        self.build(node * 2, left, middle, values)
        self.build(node * 2 + 1, middle + 1, right, values)
        self.merge(node)

    def merge(self, node):
        self.minimum[node] = min(self.minimum[node * 2], self.minimum[node * 2 + 1])

    def set_node(self, node, value):
        self.minimum[node] = value
        self.pending_set[node] = value
        self.pending_add[node] = 0

    def add_node(self, node, value):
        self.minimum[node] += value
        if self.pending_set[node] is not None:
            self.pending_set[node] += value
        else:
            self.pending_add[node] += value

    def push(self, node):
        value = self.pending_set[node]
        if value is not None:
            self.set_node(node * 2, value)
            self.set_node(node * 2 + 1, value)
            self.pending_set[node] = None
        add = self.pending_add[node]
        if add:
            self.add_node(node * 2, add)
            self.add_node(node * 2 + 1, add)
            self.pending_add[node] = 0

    def update(self, node, left, right, start, finish, kind, value):
        if start <= left and right <= finish:
            if kind == 1:
                self.add_node(node, value)
            else:
                self.set_node(node, value)
            return
        self.push(node)
        middle = (left + right) // 2
        if start <= middle:
            self.update(node * 2, left, middle, start, finish, kind, value)
        if finish > middle:
            self.update(node * 2 + 1, middle + 1, right, start, finish, kind, value)
        self.minimum[node] = max(self.minimum[node * 2], self.minimum[node * 2 + 1])

    def query(self, node, left, right, start, finish):
        if start <= left and right <= finish:
            return self.minimum[node]
        self.push(node)
        middle = (left + right) // 2
        if finish <= middle:
            return self.query(node * 2, left, middle, start, finish)
        if start > middle:
            return self.query(node * 2 + 1, middle + 1, right, start, finish)
        return min(
            self.query(node * 2, left, middle, start, finish),
            self.query(node * 2 + 1, middle + 1, right, start, finish),
        )


n, q = map(int, input().split())
editor = RangeEditor(list(map(int, input().split())))
for _ in range(q):
    operation, a, b, x = map(int, input().split())
    left, right = sorted((a - 1, b - 1))
    if operation == 3:
        print(editor.query(1, 0, n - 1, left, right))
    else:
        editor.update(1, 0, n - 1, left, right, operation, x)
