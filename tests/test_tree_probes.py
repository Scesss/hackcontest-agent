from harness.tree_probes import tree_cases


def parse_records(data):
    lines = [line.split() for line in data.decode().splitlines()]
    if lines == [["0"]]:
        return None, {}
    if len(lines[0]) == 1:
        lines = [[*lines[0], *lines[1]], *lines[2:]]
    n, root = map(int, lines[0])
    nodes = {}
    for node, key, left, right, color in lines[1:]:
        nodes[int(node)] = (
            int(key),
            None if left == "null" else int(left),
            None if right == "null" else int(right),
            color,
        )
    assert n == len(nodes)
    assert sorted(nodes) == list(range(1, n + 1))
    return root, nodes


def analyze(data):
    root, nodes = parse_records(data)
    seen = set()

    def visit(node, low, high, parent_red):
        if node is None:
            return True, True, 1
        assert node not in seen
        seen.add(node)
        key, left, right, color = nodes[node]
        left_order, left_colors, left_height = visit(left, low, key, color == "R")
        right_order, right_colors, right_height = visit(right, key, high, color == "R")
        order = low < key < high and left_order and right_order
        colors = left_colors and right_colors and not (parent_red and color == "R")
        height = left_height + (color == "B") if left_height == right_height else -1
        return order, colors, height

    order, colors, height = visit(root, float("-inf"), float("inf"), True)
    assert seen == nodes.keys()
    return order, colors, height > 0


def test_colored_tree_probes_isolate_invariants_and_preserve_structure():
    samples = [b"1 1\n1 0 null null B\n"]
    cases = dict(tree_cases(None, samples, "Check a red-black tree, n = 0 is allowed."))
    assert cases["tree_empty"] == b"0\n"
    assert all(parse_records(data) for data in cases.values())
    assert analyze(cases["tree_balanced"]) == (True, True, True)
    assert analyze(cases["tree_balanced_uneven_depths"]) == (True, True, True)
    assert analyze(cases["tree_descendant_crosses_left_bound"]) == (False, True, True)
    assert analyze(cases["tree_equal_keys"]) == (False, True, True)
    assert analyze(cases["tree_parent_and_child_red"]) == (True, False, True)
    assert not analyze(cases["tree_black_height_mismatch"])[2]
    assert all(
        node[0] < 0
        for node in parse_records(cases["tree_negative_keys_numbering"])[1].values()
    )
    assert parse_records(cases["tree_negative_keys_numbering"])[0] == 7


def test_tree_probes_infer_split_header_and_color_before_children():
    sample = {"input": "2\n1\n1 3 black 2 0\n2 1 red 0 0\n"}
    cases = dict(tree_cases(None, [sample], "Check a colored binary search tree."))
    assert cases["tree_black_singleton"] == b"1\n1\n1 0 black 0 0\n"
    assert "tree_empty" not in cases
    assert cases["tree_left_red_child"].splitlines()[-2:] == [
        b"1 0 black 2 0",
        b"2 -2 red 0 0",
    ]


def test_tree_probes_require_matching_statement_and_sample():
    valid = [b"1 1\n1 0 null null B\n"]
    invalid = [b"1 1\n1 0 nan nan B\n"]
    assert not list(tree_cases(None, valid, "Check an arbitrary tree."))
    assert not list(tree_cases(None, invalid, "Check a red-black tree."))
    assert not list(tree_cases(None, valid, "Check a red-black tree.", max_bytes=1))
