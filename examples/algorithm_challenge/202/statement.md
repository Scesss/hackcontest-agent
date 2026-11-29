# Undoable network

Maintain a partition of vertices under joining and undo operations, together with component size and connectivity queries.

## Input
The first line contains `n q` with `1 <= n <= 200` and `1 <= q <= 400`. Each of the next `q` lines contains `kind u v`, with `1 <= kind <= 4` and `1 <= u,v <= n`.

* Type 1 joins the components of `u` and `v`. Joining two already connected vertices has no effect and does not count as a change.
* Type 2 undoes the latest type 1 change that has not already been undone. If there is none, do nothing. Ignore `u` and `v`.
* Type 3 asks for the current size of the component containing `u`. Ignore `v`.
* Type 4 asks whether `u` and `v` belong to the same component.

## Output
Print one answer per query. For type 3 print a number; for type 4 print `YES` or `NO`.
