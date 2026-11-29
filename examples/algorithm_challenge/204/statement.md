# Subtrees under a moving root

A rooted tree has a changing logical root and changing vertex weights. Answer subtree sum queries with respect to the current logical root.

## Input
The first line contains `n q` with `1 <= n <= 150` and `1 <= q <= 300`. The second line contains `n` parent labels; the first parent is 0 and the parent of each other vertex `i` is in `1..i-1`. These labels describe the initial shape. The third line contains the `n` vertex weights between `-1000` and `1000`. Initially vertex 1 is the logical root.

The next `q` lines contain `kind v x`, with `kind` in `1..3`, `v` in `1..n`, and `x` in `-1000..1000`.

* Type 1 changes the logical root to `v` and ignores `x`.
* Type 2 replaces the weight of `v` with `x`.
* Type 3 asks for the sum of all weights in the subtree of `v`, including `v`, and ignores `x`.

## Output
Print one sum for every type 3 operation.
