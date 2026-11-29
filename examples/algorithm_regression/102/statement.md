# Course prerequisites

Decide whether all courses can be listed so that every prerequisite precedes its dependent course.

## Input

The first line contains `n m`, the number of courses and declarations, with `1 <= n <= 100` and `0 <= m <= 300`. Every following line contains `u v`, meaning course `u` must precede course `v`. Labels belong to `1..n`. A declaration can be repeated, and a course may list itself as a prerequisite.

## Output

Print `YES` if such an order exists or `NO` otherwise.
