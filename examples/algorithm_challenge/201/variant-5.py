from heapq import heappop, heappush


def route(adjacency, origin, goal):
    best = {origin: (0, 0)}
    queue = [(0, 0, origin)]
    while queue:
        toll, hops, current = heappop(queue)
        if best[current] != (toll, hops):
            continue
        if current == goal:
            return toll, hops
        for neighbor, weight in adjacency[current]:
            new = (toll + weight, hops + 1)
            if neighbor not in best or new < best[neighbor]:
                best[neighbor] = new
                heappush(queue, (*new, neighbor))
    return -1, -1


n, m, q = map(int, input().split())
adjacency = [[] for _ in range(n + 1)]
for _ in range(m):
    u, v, weight = map(int, input().split())
    adjacency[u].append((v, weight))
by_destination = {}
for _ in range(q):
    source, target = map(int, input().split())
    if target not in by_destination:
        by_destination[target] = route(adjacency, source, target)
    print(*by_destination[target])
