def components(count, edges):
    parent = list(range(count + 1))
    size = [1] * (count + 1)

    def find(vertex):
        while vertex != parent[vertex]:
            parent[vertex] = parent[parent[vertex]]
            vertex = parent[vertex]
        return vertex

    for a, b in edges:
        if a > b:
            continue
        left, right = find(a), find(b)
        if left == right:
            continue
        if size[left] < size[right]:
            left, right = right, left
        parent[right] = left
        size[left] += size[right]

    return len({find(v) for v in range(1, count + 1)})


n, m = map(int, input().split())
edges = [tuple(map(int, input().split())) for _ in range(m)]
print(components(n, edges))
