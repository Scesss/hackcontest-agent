from collections import deque


def is_possible(count, edges):
    adjacency = [[] for _ in range(count + 1)]
    incoming = [0] * (count + 1)
    for u, v in edges:
        if u == v:
            continue
        adjacency[u].append(v)
        incoming[v] += 1

    queue = deque(v for v in range(1, count + 1) if incoming[v] == 0)
    processed = 0
    while queue:
        u = queue.popleft()
        processed += 1
        for v in adjacency[u]:
            incoming[v] -= 1
            if incoming[v] == 0:
                queue.append(v)
    return processed == count


n, m = map(int, input().split())
edges = [tuple(map(int, input().split())) for _ in range(m)]
print("YES" if is_possible(n, edges) else "NO")
