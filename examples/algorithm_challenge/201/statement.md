# Low-cost scheduled routes

Find the cheapest route for each independent query in a directed graph. A route must first minimize total toll. Among routes with the same minimum toll, minimize the number of edges.

## Input
The first line contains `n m q` with `1 <= n <= 100`, `0 <= m <= 300`, and `1 <= q <= 100`. The next `m` lines contain `u v toll`, with both labels in `1..n` and `0 <= toll <= 1000`. Parallel edges and self-loops are allowed. The remaining `q` lines contain a start and destination, also in `1..n`.

## Output
For each query print the minimum toll and corresponding number of edges, or `-1 -1` when no route exists. A vertex can reach itself at cost and length zero.
