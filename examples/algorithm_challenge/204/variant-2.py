class Tree:
    def __init__(self, parents, weights):
        self.parent = parents
        self.weights = weights
        count = len(parents) - 1
        self.vertices = range(1, count + 1)
        children = [[] for _ in range(count + 1)]
        for node in range(2, count + 1):
            children[parents[node]].append(node)
        self.tin = [0] * (count + 1)
        self.tout = [0] * (count + 1)
        timer = 0

        def visit(vertex):
            nonlocal timer
            self.tin[vertex] = timer
            timer += 1
            for child in children[vertex]:
                visit(child)
            self.tout[vertex] = timer

        visit(1)
        self.root = 1

    def ancestor(self, upper, lower):
        return self.tin[upper] <= self.tin[lower] < self.tout[upper]

    def original_sum(self, node):
        return sum(
            self.weights[other] for other in self.vertices if self.ancestor(node, other)
        )

    def subtree_sum(self, node):
        if node == self.root:
            return self.original_sum(node)
        if not self.ancestor(node, self.root):
            return self.original_sum(node)
        child = self.root
        while self.parent[child] != node:
            child = self.parent[child]
        return sum(self.weights) - self.original_sum(child)


n, q = map(int, input().split())
parents = [0] + list(map(int, input().split()))
weights = [0] + list(map(int, input().split()))
tree = Tree(parents, weights)
for _ in range(q):
    kind, vertex, value = map(int, input().split())
    if kind == 1:
        tree.root = vertex
    elif kind == 2:
        tree.weights[vertex] = value
    else:
        print(tree.subtree_sum(vertex))
