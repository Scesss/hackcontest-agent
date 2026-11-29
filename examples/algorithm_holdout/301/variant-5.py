from heapq import heappop, heappush


def cheapest(n, routes, start, target, checkpoint):
    next_stops = [[] for _ in range(n + 1)]
    for u, v, fare, discount in routes:
        next_stops[u].append((v, fare, discount))
    initial = (start, start == checkpoint, False)
    best = {initial: 0}
    queue = [(0, initial)]

    def record(state, value):
        if state not in best or value < best[state]:
            best[state] = value
            heappush(queue, (value, state))

    while queue:
        paid, state = heappop(queue)
        if paid != best[state]:
            continue
        stop, visited, used = state
        if stop == target and visited and used:
            return paid
        for neighbor, fare, discount in next_stops[stop]:
            seen = visited or neighbor == checkpoint
            record((neighbor, seen, used), paid + fare)
            if discount and not used and not visited:
                record((neighbor, seen, True), paid + fare // 2)
    return -1


if __name__ == "__main__":
    n, m, start, target, checkpoint = map(int, input().split())
    routes = [tuple(map(int, input().split())) for _ in range(m)]
    print(cheapest(n, routes, start, target, checkpoint))
