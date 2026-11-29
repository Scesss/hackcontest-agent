# Exact item quota

Choose exactly `p` distinct items with total weight at most `capacity`. Maximize their combined value. Values can be negative.

## Input
The first line contains `n p capacity` with `1 <= p <= n <= 60` and `1 <= capacity <= 250`. The second line contains `n` weights in `1..100`. The third line contains `n` values in `-1000..1000`.

## Output
Print the maximum possible combined value, or `IMPOSSIBLE` if no subset of exactly `p` items fits.
