# Common supervisor

Find the lowest common ancestor of each pair of vertices in a rooted tree.

## Input

The first line contains `n q` with `1 <= n,q <= 200`. The second line contains exactly `n` numbers, the parents of vertices `1..n`. Vertex 1 is the root and its parent is encoded as 0. For each vertex `i >= 2`, the parent is in `1..i-1`. Each of the next `q` lines contains two labels in `1..n`, which may be equal.

## Output

For each pair, print the label of its deepest common ancestor. A vertex is its own ancestor.
