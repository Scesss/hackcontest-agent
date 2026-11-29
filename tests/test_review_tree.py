import json
from math import isqrt, sqrt
from types import SimpleNamespace

from harness.guidance import proposal
from harness.model import KNOWN_FAILURE_REVIEW, UPPER_BOUND_REVIEW, Model
from harness.review_tree import decision_routes, visible_routes
from harness.source import read_model_source


def test_functional_routes_cover_merge_certificates_trees_sweeps_and_intervals():
    cases = [
        (
            "def merge_sort(a):\n    mid = len(a) // 2",
            {"recursive merge / split-and-buffer-invariants"},
        ),
        (
            (
                "double rb = 100;\ndouble mb = (lb + rb) / 2;\ncolor[v] = c;\n"
                "cout << setprecision(8) << result;"
            ),
            {
                "search / search-ceiling",
                "search / value-and-certificate",
                "floating predicates / printed-precision",
            },
        ),
        (
            (
                "bool visit(TreeNode* node) {\n  auto l = node->left;\n"
                "  return l->key < node->key && node->color == black;\n}"
            ),
            {
                "binary-tree validation / ancestor-bounds",
                "binary-tree validation / empty-children-and-path-state",
            },
        ),
        (
            "events.append((start, value))\nevents.sort()",
            {"event sweep / objective-and-reconstruction"},
        ),
        (
            (
                "for j in range(i, min(n, i + 20)):\n"
                "    score ^= values[j]\n    maximum = max(maximum, values[j])"
            ),
            {
                "bitwise interval score / independent-interval-oracle",
                "bitwise interval score / fixed-window-length",
            },
        ),
    ]
    for source, expected in cases:
        routes = {route["path"]: route for route in decision_routes(source)}
        assert expected <= routes.keys()
        assert all(routes[path]["mode"] == "functional" for path in expected)
        assert all(routes[path]["lines"] for path in expected)


def test_tree_requires_parent_signal_and_tries_unused_functional_routes_first():
    source = "def orient(a, b): return cross(a, b)\nvertices.sort()\nif orient(a, b) == 0: pass\n"
    routes = decision_routes(source)
    assert [r["path"] for r in routes] == [
        "geometry / input-order",
        "geometry / boundary",
        "partition and allocation / ordering-and-ties",
    ]
    result = decision_routes(
        source, [{"review_path": routes[0]["path"], "verdict": "match"}]
    )
    assert result == routes[1:] + routes[:1]
    assert (
        decision_routes("values.sort()\nif x == 0: pass\n")[0]["path"]
        == "partition and allocation / ordering-and-ties"
    )


def test_functional_and_static_routes_reach_the_model_in_one_request(
    tmp_path, monkeypatch
):
    path = tmp_path / "review.py"
    path.write_text(
        "# polygon cross\n"
        "while low < high:\n"
        "    m = (low + high) // 2\n"
        "    if a[m] in values:\n"
        "        high = m\n"
    )
    assert not any(
        r["path"].startswith("geometry")
        for r in decision_routes(read_model_source(path))
    )
    task = SimpleNamespace(
        id="1",
        paths={"1": path},
        reference_path=path,
        statement="Find an index.",
        grammar=None,
        history={"1": []},
        hypotheses={"1": set()},
        known_failure=True,
    )
    model = Model(live=True, budget=1)
    seen = []

    def send(request, key, name):
        model.calls[name] += 1
        seen.extend(json.loads(request.data)["messages"])
        reply = {
            "line": 3,
            "hypothesis": "interval not updated",
            "prediction": "missing index",
            "params": {"input_text": "1\n"},
            "review_path": "search / monotone-interval",
        }
        return {"choices": [{"message": {"content": json.dumps(reply)}}]}

    monkeypatch.setattr("harness.model.token", lambda: "unused")
    monkeypatch.setattr(model, "_send", send)
    data, reply = proposal(task, "1", model, "hypothesis", lambda *a, **kw: None)
    assert data == b"1\n" and model.calls.total() == 1
    routes = json.loads(seen[1]["content"])["review_routes"]
    assert routes[0]["path"] == reply["review_path"]
    assert routes[0]["lines"] == [3]
    assert routes[-1]["mode"] == "static"
    assert "findings for cost_note" in seen[0]["content"]
    assert KNOWN_FAILURE_REVIEW in seen[0]["content"]
    assert "reference and candidate outputs" in seen[0]["content"]
    assert UPPER_BOUND_REVIEW in seen[0]["content"]


def test_gcd_is_recognized_from_the_statement_without_function_names():
    statement = "Найдите наибольший общий делитель двух натуральных чисел."
    routes = decision_routes("while b: a, b = b, a % b", statement=statement)
    assert [route["path"] for route in routes[:2]] == [
        "greatest common divisor / small-grid-and-symmetry",
        "greatest common divisor / euclidean-transition",
    ]
    assert any(
        route["path"] == "divisor arithmetic / upper-bound-prime-and-square"
        for route in routes
    )
    assert not decision_routes("index = (index + 1) % n")


def test_integer_width_route_is_static_and_cpp_only():
    source = "while (a * b > 0) { a -= b; }"
    routes = decision_routes(source, suffix=".cpp")
    product = next(r for r in routes if r["path"].endswith("product-as-sign-test"))
    assert product["mode"] == "static"
    assert "type of a*b before comparison" in product["check"]
    assert not any(
        r["path"].startswith("integer evaluation")
        for r in decision_routes("while a * b > 0: a -= b", suffix=".py")
    )


def test_sqrt_recipe_exposes_rounded_equality_and_has_priority():
    routes = decision_routes("if math.sqrt(n) == k: return True", suffix=".py")
    assert routes[0]["path"] == "floating predicates / square-root-equality"
    k = 2**27
    n = k * k + 1
    assert sqrt(n) == k and isqrt(n) ** 2 != n


def test_specific_endpoint_recipe_and_unrelated_source_signals():
    source = "if h1 * 60 + m1 > h2 * 60 + m1:\n    emit(h2 * 60 + m2)"
    assert (
        decision_routes(source)[0]["path"] == "periodic intervals / endpoint-components"
    )
    safe_guard = source.replace("> h2 * 60 + m1", "> h2 * 60 + m2")
    assert not any(
        r["path"].endswith("endpoint-components") for r in decision_routes(safe_guard)
    )
    unrelated = "if not oriented: adj[u].append(v)\nif remaining % price != 0: pass"
    assert not any(
        r["path"].startswith(("geometry", "divisor arithmetic"))
        for r in decision_routes(unrelated)
    )


def test_route_cap_is_applied_after_filtering_visible_lines():
    routes = [
        {"path": f"route {line}", "mode": "functional", "lines": [line]}
        for line in range(1, 9)
    ]
    assert visible_routes(routes, {8}) == [routes[-1]]


def test_cyclic_prefix_route_checks_both_ends_of_the_scan():
    source = "int best = slice_max(prefix[target], start, end);\n"
    routes = decision_routes(source, suffix=".cpp")
    route = next(r for r in routes if r["path"].endswith("cyclic-competition"))
    assert route["lines"] == [1]
    assert "origin, the destination" in route["check"]
    assert "wrapped and an unwrapped" in route["check"]


def test_prefix_hash_route_keeps_update_and_predicate_in_focus():
    source = (
        "std::unordered_map<int, int> prefix_lengths;\n"
        "int best = slice_max(prefix_lengths[target], start, end);\n"
    )
    rolling_hash = (
        "hashes[i].push_back((base * hashes[i].back() + ch) % modulus);\n"
        "if (hashes[i][middle + 1] == hashes[j][middle + 1]) left = middle + 1;\n"
    )
    routes = decision_routes(source + rolling_hash, suffix=".cpp")
    first = routes[0]
    assert first["path"] == "prefix comparisons / exact-equality"
    assert first["lines"] == [3, 4]
    assert "first length queried by binary search" in first["check"]
    assert not any(
        route["path"].endswith("exact-equality")
        for route in decision_routes(source, suffix=".cpp")
    )


def test_edge_membership_route_preserves_parallel_records():
    source = "bfs(s);\nif (dist_s[u] + 1 + dist_t[v] == dist_s[t]) ++used;\n"
    routes = decision_routes(source, suffix=".cpp")
    route = next(r for r in routes if r["path"].endswith("edge-membership"))
    assert route["lines"] == [2]
    assert "Only one orientation" in route["check"]
    assert "union of edge IDs" in route["check"]
    unrelated = "bfs(s);\nif (dist[v] == -1) visit(v);\nif (route[j] == route[j-1] + 1) visit(u);"
    assert not any(
        r["path"].endswith("edge-membership") for r in decision_routes(unrelated)
    )


def test_tournament_route_applies_to_anonymous_output_code():
    routes = decision_routes(
        "print(*matrix)", statement="Турнир с одним матчем на пару."
    )
    totals = next(r for r in routes if r["path"].endswith("constant-match-total"))
    assert "2k*n*(n-1)/2" in totals["check"] and "m smallest" in totals["check"]


def test_source_only_reply_records_branch_without_creating_input(tmp_path):
    source = tmp_path / "candidate.py"
    source.write_text("while b: a,b = b,a%b\n")
    model = Model(budget=1)
    review_path = "greatest common divisor / euclidean-transition"
    reply = {
        "status": "no_case",
        "reason": "Transitions agree",
        "review_path": review_path,
    }
    model.replies = {"hypothesis:1-1": [reply]}
    task = SimpleNamespace(
        id="1",
        paths={"1": source},
        reference_path=source,
        statement="Find the gcd.",
        grammar=None,
        history={"1": []},
        hypotheses={"1": set()},
    )
    events = []
    data, actual = proposal(
        task, "1", model, "hypothesis", lambda name, **fields: events.append(name)
    )
    assert data is None and actual == reply
    assert events == ["review_without_input"]
    assert task.history["1"] == [
        {
            "verdict": "no_case",
            "reason": "Transitions agree",
            "review_path": review_path,
        }
    ]
