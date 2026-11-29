# Inclusive range ledger

An array supports adding an amount to every element of a range and reading the current sum on a range.

## Input

The first line contains `n q` with `1 <= n,q <= 200`. The next line contains `n` initial values between `-1000` and `1000`. Each of the next `q` lines contains four integers `kind a b delta`, with `kind` equal to 1 or 2, `a,b` in `1..n`, and `delta` between `-1000` and `1000`. Endpoints can be in either order. The range includes both endpoints.

Operation 1 adds `delta` to each element of the range. Operation 2 reads its sum, ignoring the fourth field.

## Output

Print one sum per operation 2, in the order in which the queries occur.
