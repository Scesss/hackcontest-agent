# Directed shortest route

Compute the number of edges on a shortest route from vertex `s` to vertex `t` in a directed unweighted graph.

## Input

The first line contains `n m` with `1 <= n <= 100` and `0 <= m <= 300`. The next `m` lines contain directed edges `u v`. The last line contains `s t`. Every vertex label belongs to `1..n`. Parallel edges and self-loops are permitted.

## Output

Print the minimum number of edges, or `-1` if `t` is unreachable. The distance from a vertex to itself is zero.
