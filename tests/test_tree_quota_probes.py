from harness.inputs import Grammar
from harness.tree_quota_probes import tree_quota_applies, tree_quota_cases


def tree_grammar(*, zero_based=False):
    header = [{"name": "n", "min": 1, "max": 200}, {"name": "k", "min": 0, "max": 70}]
    parents = {"name": "parent", "count": "$n", "min": -int(zero_based), "max": "$n"}
    weights = {"name": "weight", "count": "$n", "min": -20, "max": 10}
    arrays = [parents, weights]
    if zero_based:
        header.reverse()
        arrays.reverse()
    return Grammar(
        {
            "kind": "rows",
            "sections": [{"fields": header}, *({"fields": [f]} for f in arrays)],
        }
    )


def test_tree_quota_probes_cover_competing_branches_and_impossible_exact_size():
    grammar = tree_grammar()
    statement = "Выберите в дереве ровно K непересекающихся пар. У вершин есть веса."
    assert tree_quota_applies(grammar, statement)
    cases = list(tree_quota_cases(grammar, statement))
    assert cases and len({data for _, data in cases}) == len(cases)
    assert any("nested_forks" in name for name, _ in cases[:16])
    assert any("separated_path" in name for name, _ in cases)
    assert any("competing_star" in name and name.endswith("_k2") for name, _ in cases)
    assert any("all_negative" in name for name, _ in cases)
    assert not list(tree_quota_cases(grammar, statement, max_bytes=3))
    for _, data in cases:
        assert grammar.valid(data)
        (n, k), parents, weights = [
            list(map(int, line.split())) for line in data.splitlines()
        ]
        assert 0 <= k <= n // 2
        assert len(parents) == len(weights) == n
        assert parents[0] == 0
        assert all(1 <= p < vertex for vertex, p in enumerate(parents[1:], 2))


def test_exact_quota_supports_explicit_zero_based_indexing_and_row_roles():
    grammar = tree_grammar(zero_based=True)
    statement = "Choose exactly k disjoint pairs in a zero-based weighted tree."
    cases = list(tree_quota_cases(grammar, statement, max_bytes=20))
    assert cases and all(len(data) <= 20 and grammar.valid(data) for _, data in cases)
    for _, data in cases:
        (k, n), weights, parents = [
            list(map(int, line.split())) for line in data.splitlines()
        ]
        assert 0 <= k <= n // 2
        assert len(parents) == len(weights) == n
        assert parents[0] == -1
        assert all(0 <= p < vertex for vertex, p in enumerate(parents[1:], 1))
    assert not tree_quota_applies(grammar, statement.replace("exactly", "at most"))
    assert not tree_quota_applies(grammar, statement.replace("tree", "network"))
    grammar.spec["sections"][1]["fields"][0]["min"] = "$unknown"
    assert not tree_quota_applies(grammar, statement)
