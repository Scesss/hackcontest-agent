"""Generate binary-search-tree invariants in a sample-confirmed colored format."""

import re
from dataclasses import dataclass, replace

from .inputs import EXPANDED_INPUT_BYTES

COLORED_BST = re.compile(
    r"\b(?:red[- ]black\w*|красно[- ]ч[её]рн\w*|colou?red binary search tree)\b",
    re.IGNORECASE,
)
EMPTY = re.compile(
    r"\b(?:n\s*=\s*0|0\s*(?:≤|<=|\\leq?)\s*n|empty tree (?:is )?(?:allowed|permitted)|"
    r"tree can be empty|дерево может быть пуст\w*)\b",
    re.IGNORECASE,
)
COLOR_PAIRS = (("R", "B"), ("r", "b"), ("red", "black"), ("RED", "BLACK"))


@dataclass(frozen=True)
class Layout:
    split_header: bool
    color_column: int
    sentinel: str
    red: str
    black: str
    reversed_rows: bool


@dataclass(frozen=True)
class Node:
    key: int
    left: int | None = None
    right: int | None = None
    red: bool = False


def _sample_text(sample):
    if isinstance(sample, dict):
        sample = sample.get("input")
    if isinstance(sample, bytes):
        try:
            return sample.decode("ascii")
        except UnicodeDecodeError:
            return ""
    return sample if isinstance(sample, str) else ""


def _layout(lines):
    if len(lines) < 2 or len(lines[0]) not in (1, 2):
        return None
    split = len(lines[0]) == 1
    if split and len(lines[1]) != 1:
        return None
    try:
        n, root = map(int, lines[0] + lines[1] if split else lines[0])
        rows = lines[2:] if split else lines[1:]
        if n != len(rows) or not 1 <= root <= n or any(len(row) != 5 for row in rows):
            return None
        ids = [int(row[0]) for row in rows]
        if set(ids) != set(range(1, n + 1)):
            return None
        for row in rows:
            int(row[1])
    except ValueError:
        return None

    allowed_ids = {str(node) for node in range(1, n + 1)}
    for column, left, right in ((4, 2, 3), (2, 3, 4)):
        actual_colors = {row[column] for row in rows}
        non_ids = {row[i] for row in rows for i in (left, right)} - allowed_ids
        if len(non_ids) != 1:
            continue
        sentinel = next(iter(non_ids))
        if sentinel.lower() not in {"null", "nil", "none", "-", "-1", "0"}:
            continue
        for red, black in COLOR_PAIRS:
            if actual_colors <= {red, black}:
                return Layout(split, column, sentinel, red, black, ids != sorted(ids))
    return None


def _encode(layout, nodes, *, renumber=False):
    size = len(nodes)
    if size == 0:
        return b"0\n"
    numbers = list(range(1, size + 1))
    if renumber:
        numbers.reverse()
    header = "\n" if layout.split_header else " "
    lines = [f"{size}{header}{numbers[0]}"]
    order = sorted(range(size), key=numbers.__getitem__, reverse=layout.reversed_rows)
    for i in order:
        node = nodes[i]
        left = layout.sentinel if node.left is None else str(numbers[node.left])
        right = layout.sentinel if node.right is None else str(numbers[node.right])
        color = layout.red if node.red else layout.black
        values = (
            (left, right, color) if layout.color_column == 4 else (color, left, right)
        )
        lines.append(" ".join((str(numbers[i]), str(node.key), *values)))
    return ("\n".join(lines) + "\n").encode("ascii")


def _changed(nodes, index, **values):
    return (*nodes[:index], replace(nodes[index], **values), *nodes[index + 1 :])


def _colored_inputs(allow_empty):
    if allow_empty:
        yield "tree_empty", (), False
    yield "tree_black_singleton", (Node(0),), False
    yield "tree_red_root", (Node(-1, red=True),), False

    balanced = (
        Node(8, 1, 2),
        Node(4, 3, 4, True),
        Node(12, 5, 6, True),
        Node(2),
        Node(6),
        Node(10),
        Node(14),
    )
    yield "tree_balanced", balanced, False
    yield "tree_descendant_crosses_left_bound", _changed(balanced, 4, key=9), False
    yield "tree_descendant_crosses_right_bound", _changed(balanced, 5, key=7), False
    yield "tree_equal_keys", _changed(balanced, 4, key=8), False

    for side in ("left", "right"):
        root = Node(0, **{side: 1})
        key = -2 if side == "left" else 2
        yield f"tree_{side}_red_child", (root, Node(key, red=True)), False
        yield f"tree_{side}_black_child", (root, Node(key)), False

    both_black = (
        Node(0, 1, 2),
        Node(-4, 3, red=False),
        Node(4),
        Node(-6, red=True),
    )
    yield "tree_balanced_uneven_depths", both_black, True
    yield "tree_black_height_mismatch", _changed(both_black, 3, red=False), False
    yield (
        "tree_parent_and_child_red",
        tuple(replace(node, red=i > 0) for i, node in enumerate(balanced)),
        False,
    )
    yield (
        "tree_negative_keys_numbering",
        tuple(replace(node, key=node.key - 100) for node in balanced),
        True,
    )
    yield "tree_numbering_does_not_order_keys", balanced, True

    swapped_children = (Node(0, 1, 2), Node(1, red=True), Node(-1, red=True))
    yield "tree_swapped_children", swapped_children, True


def tree_cases(grammar, samples, statement, *, max_bytes=EXPANDED_INPUT_BYTES):
    """Yield structurally sound input trees for validator and oracle comparison."""
    if max_bytes < 1 or not COLORED_BST.search(statement):
        return
    texts = [_sample_text(sample) for sample in samples]
    layouts = [
        layout
        for text in texts
        if (
            layout := _layout(
                [line.split() for line in text.splitlines() if line.strip()]
            )
        )
        is not None
    ]
    if not layouts:
        return
    selected = layouts[0]
    if any(layout.reversed_rows for layout in layouts):
        selected = replace(selected, reversed_rows=True)
    allow_empty = bool(EMPTY.search(statement.replace("$", ""))) or any(
        text.split() == ["0"] for text in texts
    )
    seen = set()
    for name, nodes, renumber in _colored_inputs(allow_empty):
        data = _encode(selected, nodes, renumber=renumber)
        if len(data) > max_bytes or data in seen:
            continue
        if grammar is not None and not grammar.valid(data, expanded=True):
            continue
        seen.add(data)
        yield name, data
