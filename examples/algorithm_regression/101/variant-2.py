from collections import deque


def shortest_path(adjacency, start, target):
    if start == target:
        return -1
    distance = {start: 0}
    queue = deque([start])
    while queue:
        vertex = queue.popleft()
        if vertex == target:
            break
        for neighbor in adjacency[vertex]:
            if neighbor not in distance:
                distance[neighbor] = distance[vertex] + 1
                queue.append(neighbor)
    return distance.get(target, -1)


n, m = map(int, input().split())
adjacency = [[] for _ in range(n + 1)]
for _ in range(m):
    u, v = map(int, input().split())
    adjacency[u].append(v)
start, target = map(int, input().split())
print(shortest_path(adjacency, start, target))
