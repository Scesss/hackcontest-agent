def process(count, operations):
    parent = list(range(count + 1))
    size = [1] * (count + 1)
    history = []

    def leader(vertex):
        while parent[vertex] != vertex:
            vertex = parent[vertex]
        return vertex

    for kind, a, b in operations:
        if kind == 1:
            left, right = leader(a), leader(b)
            if left == right:
                history.append((left, right, size[left]))
                continue
            if size[left] < size[right]:
                left, right = right, left
            history.append((left, right, size[left]))
            parent[right] = left
            size[left] += size[right]
        elif kind == 2:
            if history:
                left, right, previous = history.pop()
                parent[right] = right
                size[left] = previous
        elif kind == 3:
            print(size[leader(a)])
        else:
            print("YES" if leader(a) == leader(b) else "NO")


n, q = map(int, input().split())
process(n, [tuple(map(int, input().split())) for _ in range(q)])
