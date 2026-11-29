"""Choose compact correctness review cards for the current task and candidate."""

import re
from dataclasses import dataclass

from .string_probes import textbook_strings


@dataclass(frozen=True)
class ReviewSkill:
    id: str
    prompt: str
    statement: str = ""
    source: str = ""
    kind: str = ""
    group: str = ""
    statement_weight: int = 4


BOUNDARIES = ReviewSkill(
    "boundaries",
    "Trace the smallest legal instance, then the first case with a choice. Check "
    "endpoint inclusion, index origin and the tie rule on one reachable branch. "
    "Use an empty instance, equal values or a second record only if allowed.",
)

BASIC_SKILLS = (
    ReviewSkill(
        "numeric",
        "Compute the exact intermediate at the suspect expression, including the "
        "operand types before widening. Choose legal values on either side of a "
        "reachable sign, remainder or representable-range boundary and trace the "
        "difference to the final answer.",
        statement=(
            r"\b(?:переполн\w*|остат\w*|по\s+модулю|отрицательн\w+\s+(?:числ|вес|значен)\w*|"
            r"remainder|modulo|negative\s+(?:integers?|values?|weights?)|overflow)\b"
        ),
        source=(
            r"\b(?:int(?:32|64)_t|long\s+long|int_max|numeric_limits)\b|"
            r"(?:\w|[)\]])\s*%\s*(?:\w|[(+-])|(?:\w|[)\]])\s*//\s*[A-Za-z_(+-]"
        ),
    ),
    ReviewSkill(
        "output_contract",
        "Trace one branch returning no answer or a witness. Check the exact "
        "required sentinel, output count and tie rule. If several witnesses are "
        "allowed, show which stated property the output violates.",
        statement=(
            r"если\s+(?:(?:решений|ответов)\s+несколько|(?:решени\w*|пут\w*|ответ\w*)\s+не\s+существ\w*)|"
            r"выведите\s+люб(?:ой|ое|ую)\s+(?:ответ|решени\w*|пут\w*|раскраск\w*|из\s+них)|проверке\s+раскраски|"
            r"\b(?:any\s+(?:valid\s+)?(?:solution|answer|path|coloring)|no\s+(?:solution|path)\s+exists)\b"
        ),
        source=r"\b(?:impossible|no_solution|no_path|nullopt)\b",
    ),
)

ALGORITHM_SKILLS = (
    ReviewSkill(
        "monotone_search",
        "Check the minimum or maximum feasible integer at the left bound, right bound "
        "and one equality. Trace updates when two candidates remain, including exact "
        "division and the no-feasible-answer convention.",
        statement=r"\b(?:бинарн\w* поиск\w*|двоичн\w* поиск\w*|binary search|least feasible|minimum feasible)\b",
        source=r"\b(?:lower_bound|upper_bound|bisect_left|bisect_right)\b|(?:lo|left)\s*<\s*(?:hi|right)\b",
    ),
    ReviewSkill(
        "dynamic_states",
        "Enumerate the smallest feasible choices. Trace an unreachable state, an "
        "initial state and the first update that reuses a value. Check whether the "
        "empty choice is legal and whether circular endpoints can both be chosen.",
        statement=r"\b(?:рюкзак\w*|динамическ\w* программировани\w*|knapsack|dynamic programming|independent set on a cycle)\b",
        source=r"\b(?:dp|memo|knapsack)\s*[\[(]",
    ),
    ReviewSkill(
        "shortest_paths",
        "Use a small graph with a same-source target or two routes where the later "
        "route is shorter. Check unreachable vertices, direction and what each visited "
        "or distance update promises. Preserve multiplicity if the statement counts edges.",
        statement=r"\b(?:кратчайш\w*\s+(?:пут\w*|расстоян\w*)|shortest\s+paths?|minimum number of directed edges)\b",
        source=r"\b(?:bfs|dijkstra|deque|bellman_ford)\b",
        group="topology",
        statement_weight=7,
    ),
    ReviewSkill(
        "bitwise_prefixes",
        "Trace the prefix XOR before the first element and both endpoints of a "
        "two-element range. Check repeated prefixes, the highest permitted bit and "
        "mask application order. Compare against direct enumeration on a small array.",
        statement=r"\b(?:побитов\w*\s+(?:или|и|исключающ\w*|операц\w*)|битов\w* маск\w*|xor|bitwise)\b",
        source=r"\b(?:prefix_xor|xor_prefix|bitwise_trie|bitset)\b|\^=|1\s*<<\s*\w+",
    ),
    ReviewSkill(
        "greedy_order",
        "Find two equal-key or near-equal choices whose ordering changes a later "
        "decision. Swap their order and enumerate the tiny feasible solutions to "
        "check the chosen tie rule and whether a jump loses a feasible answer.",
        statement=r"\b(?:жадн\w* алгоритм\w*|greedy|interval scheduling)\b",
        source=r"\b(?:greedy|tie_break)\b",
    ),
    ReviewSkill(
        "range_sums",
        "Compare direct summation with the claimed range formula on one-element, "
        "whole-range and rightmost intervals. Use a legal negative value or repeated "
        "prefix sum to check the identity and inclusive endpoint conversion.",
        statement=r"\b(?:префиксн\w* сумм\w*|prefix sums?|range aggregation)\b",
        source=r"\b(?:prefix_sum|prefix_sums|range_sum|fenwick)\b",
        group="state",
        statement_weight=3,
    ),
)

# The course notes motivate these cards. Each recipe derives a fresh instance
# from the task's constraints, so the notes themselves are not a runner dependency.
COURSE_SKILLS = (
    ReviewSkill(
        "tree_invariants",
        "Trace the invariant across a whole subtree. Compare an ancestor bound "
        "with a local parent-child bound, or compare two root-to-leaf paths. Try "
        "one legal change to a small tree and trace any required leaf sentinel.",
        statement=(
            r"\b(?:красно[- ]ч[её]рн\w*|бинарн\w*\s+дерев\w*|дерев\w*\s+поиска|"
            r"black[ -]height|red[ -]black|binary\s+(?:search\s+)?trees?)\b"
        ),
        source=r"\b(?:black_?height|red_?black|is_?bst|inorder|is_?balanced)\b",
        group="topology",
        statement_weight=7,
    ),
    ReviewSkill(
        "graph_structure",
        "Choose one legal graph shape relevant to the comparison: parallel edges, "
        "a cycle, an unreachable vertex or a later shorter route. Track edge "
        "identity and direction where required. Recheck the result after a legal "
        "vertex relabeling if label order may matter.",
        statement=(
            r"\b(?:граф\w*|кратн\w*\s+р[её]бр\w*|компонент\w*\s+связност\w*|"
            r"кратчайш\w*\s+пут\w*|graphs?|edges?|shortest\s+paths?)\b"
        ),
        source=r"\b(?:adj|adjacency|dijkstra|bfs|dfs|multigraph|outdegree|indegree)\b",
        kind="graph",
        group="topology",
    ),
    ReviewSkill(
        "persistent_versions",
        "Create two descendants from the same old version. Modify one descendant "
        "and query or inspect the other descendant and their parent. Compare with "
        "copies of the small states to detect an update leaking between versions.",
        statement=(
            r"\b(?:персистент\w*|клон\w*|(?:стар\w*|предыдущ\w*|нулев\w*)\s+верси\w*|"
            r"persistent|versioned|rollback)\b"
        ),
        source=r"\b(?:persistent\w*|rollback\w*|clone_(?:node|root)|version_roots?)\b",
        group="state",
        statement_weight=7,
    ),
    ReviewSkill(
        "update_queries",
        "Trace a query, an update, and a query of the same range on a tiny "
        "instance. Compare with direct recomputation. Try repeated writes to "
        "one index or overlapping updates to reveal stale aggregates or tags.",
        statement=(
            r"\b(?:изменени\w*\s+(?:значени\w*\s+)?(?:элемент\w*|на\s+отрезке)|обновлени\w*\s+(?:элемент\w*|значени\w*)|"
            r"дерев\w*\s+отрезков|point\s+updates?|range\s+(?:updates?|queries)|"
            r"segment\s+trees?)\b"
        ),
        source=(
            r"\b(?:segtree|segment_tree|fenwick|lazy_tag)\b|"
            r"\A(?s:(?=.*\b(?:update|modify)\w*\b)(?=.*\bquery\w*\b))"
        ),
        group="state",
    ),
    ReviewSkill(
        "exact_string_equality",
        "Check lengths and compare the exact characters of both slices. Trace endpoint "
        "conversion and prefix alignment at two different offsets. Test an equal pair, "
        "a proper prefix, and a pair sharing a long prefix with one changed character. "
        "Use direct comparison as the oracle for each claimed match.",
        statement=(
            r"х[еэ]ш\w*|сравн\w*\s+(?:две\s+)?(?:строк\w*|подстрок\w*)|"
            r"равенств\w*\s+(?:строк\w*|подстрок\w*)|"
            r"\b(?:rolling hash|substring equality|compar\w*\s+(?:two\s+)?(?:strings?|substrings?))\b"
        ),
        source=r"\b(?:rolling_?hash|prefix_?hash|string_?hash|substring_?hash|get_?hash)\b",
        statement_weight=7,
    ),
    ReviewSkill(
        "string_prefixes",
        "Use a short word that is a proper prefix of another word, or a pattern "
        "that overlaps itself. Trace terminal states, suffix fallback and the "
        "last processed character. Compare occurrences or order with direct "
        "matching or sorting.",
        statement=(
            r"\b(?:подстрок\w*|префикс[- ]функци\w*|z[- ]функци\w*|ахо[- ]корасик\w*|"
            r"(?:префикс|суффикс)\w*\s+(?:строк\w*|слов\w*)|"
            r"лексикографическ\w*\s+поряд\w*|substrings?|trie|prefix\s+function|"
            r"pattern\s+matching)\b"
        ),
        source=r"\b(?:aho_corasick|prefix_function|z_function|suffix_link|kmp)\b",
        kind="word",
    ),
    ReviewSkill(
        "geometry_degeneracy",
        "Compute orientation or overlap exactly where possible. Test a touching, "
        "coincident or collinear case and a nearby separated or overlapping case. "
        "For segments and rays, check bounds separately from collinearity. Trace "
        "the required branch and any output tolerance.",
        statement=(
            r"\b(?:геометри\w*|коллинеар\w*|многоугольник\w*|на\s+плоскости|"
            r"пересечени\w*\s+(?:прям\w*|луч\w*)|перекрыва\w*\s+част\w*\s+боков\w*\s+гран\w*|geometry|collinear|"
            r"polygons?|line\s+intersection)\b"
        ),
        source=r"\b(?:cross_?prod(?:uct)?|orient2d|collinear|polygon|ccw)\b",
    ),
)


def select_skills(
    statement: str, source: str, *, grammar: dict | None = None
) -> list[dict[str, str]]:
    """Return the baseline card and at most two evidence-ranked specialists."""
    kind = (grammar or {}).get("kind")

    def strength(skill: ReviewSkill) -> int:
        if skill.id == "exact_string_equality" and not textbook_strings(statement):
            return 0
        # An explicit task requirement outweighs a name or operator in the source.
        score = 0
        if skill.statement and re.search(skill.statement, statement, re.IGNORECASE):
            score += skill.statement_weight
        if skill.source and re.search(skill.source, source, re.IGNORECASE):
            score += 2
        if skill.kind == kind:
            score += 1
        return score

    ranked = [
        (strength(skill), skill)
        for skill in (*BASIC_SKILLS, *COURSE_SKILLS, *ALGORITHM_SKILLS)
    ]
    selected = [BOUNDARIES]
    groups = set()
    for score, skill in sorted(ranked, key=lambda item: -item[0]):
        if score == 0 or len(selected) == 3:
            break
        if skill.group and skill.group in groups:
            continue
        selected.append(skill)
        if skill.group:
            groups.add(skill.group)
    return [{"id": skill.id, "prompt": skill.prompt} for skill in selected]
