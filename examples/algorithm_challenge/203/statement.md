# Layered range edits

An array supports range addition and range assignment. Answer minimum queries in order, after applying all preceding updates.

## Input
The first line contains `n q` with `1 <= n <= 256` and `1 <= q <= 500`. The next line contains `n` initial integers between `-1000` and `1000`. Each subsequent operation contains four integers `kind u v x`, with `kind` in `1..3`, `u,v` in `1..n`, and `x` in `-1000..1000`. The inclusive range runs from the smaller endpoint to the larger.

* Type 1 adds `x` throughout the range.
* Type 2 assigns `x` throughout the range.
* Type 3 asks for the minimum in the range and ignores `x`.

## Output
Print each queried minimum.
