def lowest_common_ancestor(parent, depth, left, right):
    if left != right and depth[left] == depth[right]:
        return parent[left]
    while depth[left] > depth[right]:
        left = parent[left]
    while depth[right] > depth[left]:
        right = parent[right]
    while left != right:
        left = parent[left]
        right = parent[right]
    return left


n, q = map(int, input().split())
parent = [0] + list(map(int, input().split()))
depth = [0] * (n + 1)
for vertex in range(2, n + 1):
    depth[vertex] = depth[parent[vertex]] + 1
for _ in range(q):
    a, b = map(int, input().split())
    print(lowest_common_ancestor(parent, depth, a, b))
