import pytest

from harness.skills import select_skills


@pytest.mark.parametrize(
    ("statement", "source", "grammar", "expected"),
    (
        ("В первой строке дано число N", "print(n)", None, ("boundaries",)),
        ("Остаток", "answer = n % m", None, ("boundaries", "numeric")),
        (
            "Дан массив целых неотрицательных чисел.",
            "struct trie { int x; }; auto middle = n // 2;",
            {"kind": "array"},
            ("boundaries",),
        ),
        (
            "Если возможно несколько минимальных наборов, выведите любой из них.",
            "",
            None,
            ("boundaries", "output_contract"),
        ),
        (
            "Дан граф с кратными рёбрами. Если решений несколько, выведите любое.",
            "def bfs(): pass",
            None,
            ("boundaries", "graph_structure", "output_contract"),
        ),
        (
            "Гарантируется, что заданный граф — бинарное дерево.",
            "def dfs(root): pass",
            {"kind": "graph"},
            ("boundaries", "tree_invariants"),
        ),
        (
            "Даны персистентные версии дерева отрезков.",
            "def update(): pass\ndef query(): pass",
            None,
            ("boundaries", "persistent_versions"),
        ),
        (
            "Поддержите изменение значения элемента и максимум на отрезке.",
            "",
            None,
            ("boundaries", "update_queries"),
        ),
        (
            "Найдите вхождения образца",
            "border = prefix_function(pattern)",
            {"kind": "word"},
            ("boundaries", "string_prefixes"),
        ),
        (
            "Найдите точку пересечения прямых",
            "def ccw(a, b, c): pass",
            None,
            ("boundaries", "geometry_degeneracy"),
        ),
    ),
)
def test_select_skills(statement, source, grammar, expected):
    selected = select_skills(statement, source, grammar=grammar)

    assert tuple(card["id"] for card in selected) == expected
    assert all(card["prompt"].strip() for card in selected)


def test_selection_prioritizes_task_evidence_and_bounds_prompt_context():
    selected = select_skills(
        "Дан граф с циклами. Если решений несколько, выведите любое.",
        "long long k = x % y;",
    )

    assert [card["id"] for card in selected] == [
        "boundaries",
        "output_contract",
        "graph_structure",
    ]
