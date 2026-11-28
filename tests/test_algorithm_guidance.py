import json

import pytest

from harness.algorithms import algorithm_reviews
from harness.distance import difference_lines, distance_inputs
from harness.engine import evaluate
from harness.model import Model


def test_distance_sites_preserve_the_mathematical_distinction():
    statement = "Find the distance on the number line."
    assert difference_lines("d = a-b\ne = abs((a-b))", ".py", statement) == [1]
    assert (
        difference_lines(
            "int d(int a,int b){\nreturn std::abs((a-b));\n}", ".cpp", statement
        )
        == []
    )
    assert difference_lines(
        "int d(int a,int b){\nreturn a - b; // abs(a-b)\n}", ".cpp", statement
    ) == [2]
    assert (
        difference_lines("return_code = x-y", ".py", "Return the signed displacement.")
        == []
    )
    assert distance_inputs("{a} {b}", {"a": "-2.75", "b": 1}) == (
        b"-2.75 1",
        b"1 -2.75",
        b"-2.75 -2.75",
    )
    for bad in ({"a": "1.0", "b": 1}, {"a": "nan", "b": 1}, {"a": True, "b": 2}):
        with pytest.raises(ValueError):
            distance_inputs("{a} {b}", bad)


def test_algorithm_anchors_exclude_strings_and_distinguish_queues():
    cpp = 'const char* s="bfs";\n/* std::queue<int> q; */\nvoid dijkstra() {\nstd::priority_queue<int> heap;\nint dist = 0;\n}'
    assert [r["algorithm"] for r in algorithm_reviews(cpp, ".cpp")] == ["Dijkstra"]
    src = '"""\ndijkstra()\nbfs()\n"""\nwhile b:\n    a, b = b, a%b\n'
    (euclid,) = algorithm_reviews(src, ".py")
    assert euclid["algorithm"] == "Euclid" and euclid["lines"] == [6]
    assert algorithm_reviews("n = x % m", ".py") == []
    assert "Binary search" in [
        r["algorithm"]
        for r in algorithm_reviews("while low < high:\n    mid = (low+high)//2", ".py")
    ]


@pytest.mark.docker
def test_one_distance_proposal_runs_both_orders_and_equality(tmp_path):
    meta = {
        "id": "1",
        "statement": "Print the distance between the two numbers.",
        "reference": "ref.py",
        "solutions": {"1": "candidate.py", "2": "ref.py"},
        "grammar": {
            "kind": "rows",
            "sections": [
                {
                    "repeat": 1,
                    "fields": [
                        {"name": "a", "type": "int", "min": -5, "max": 5},
                        {"name": "b", "type": "int", "min": -5, "max": 5},
                    ],
                }
            ],
        },
        "complete": True,
        "compare": {"kind": "tokens"},
    }
    shared = "a,b=map(int,input().split())\n"
    (tmp_path / "ref.py").write_text(shared + "print(abs(a-b))")
    (tmp_path / "candidate.py").write_text(shared + "print(a-b)")
    manifest = tmp_path / "problem.json"
    manifest.write_text(json.dumps(meta))
    model = Model(budget=1)
    model.replies = {
        "hypothesis:1-1": [
            {
                "line": 2,
                "hypothesis": "signed distance",
                "prediction": "negative for the reverse order",
                "params": {
                    "input_text": "{a} {b}\n",
                    "distance_probe": {"a": 2, "b": -3},
                },
            }
        ]
    }
    out = tmp_path / "run"
    report = evaluate([manifest], out, tmp_path / "cache", model, "guided", 0, 1, 0)
    assert report["found"] == {"1-1": "hypothesis"} and report["model_requests"] == 1
    assert (out / "cases/1-1.in").read_bytes() == b"-3 2\n"
    proof = json.loads((out / "cases/1-1.json").read_text())
    assert proof["proposal"]["endpoint_order"] == "b,a"
    events = map(json.loads, (out / "events.jsonl").read_text().splitlines())
    assert [
        e["input"] for e in events if e["event"] == "run" and e["pair"] == "1-2"
    ] == ["2 -3\n", "-3 2\n", "2 2\n"]


@pytest.mark.parametrize(
    "suffix,source",
    [
        (".py", "m = (lo+hi)//2"),
        (".cpp", "int m = (l+r)/2;"),
        (".py", "m = left + ((right-left) >> 1)"),
        (".cpp", "return std::upper_bound(a,b,x);"),
    ],
)
def test_search_with_nonstandard_midpoint_name(suffix, source):
    from harness.algorithms import BINARY_REVIEW

    assert {
        "algorithm": "Binary search",
        "lines": [1],
        "check": BINARY_REVIEW,
    } in algorithm_reviews(source, suffix)


@pytest.mark.parametrize("action", ["direct", "hypothesis"])
@pytest.mark.parametrize("suffix", [".py", ".cpp"])
def test_review_checklist_reaches_model_within_budget(
    tmp_path, monkeypatch, action, suffix
):
    from types import SimpleNamespace

    from harness.guidance import CPP_RANGE, proposal
    from harness.model import COST_REVIEW
    from harness.modular import SIGNED_REMAINDER

    py = """def identity(x):
    return x

def search(lo, hi):
    m = (lo+hi)//2
    INF = 100
    hash_value = m % 5
    distance = float(m)
    return m
"""
    cpp = """int identity(int x) {
    return x;
}
int search(int lo, int hi) {
    int m = (lo+hi)/2;
    const int INF = 100;
    auto hash_value = m % 5;
    double distance = m;
    return m;
}
"""
    path = tmp_path / ("solution" + suffix)
    path.write_text(py if suffix == ".py" else cpp)
    task = SimpleNamespace(
        id="1",
        paths={"1": path},
        reference_path=path,
        statement="Graph with n vertices.",
        grammar=None,
        history={"1": []},
        hypotheses={"1": set()},
        reviews={},
    )
    model = Model(live=True, budget=2)
    calls = []
    events = []

    def send(request, key, name):
        model.calls[name] += 1
        messages = json.loads(request.data)["messages"]
        prompt = "\n".join(m["content"] for m in messages)
        is_block = name.startswith("block_review:")
        calls.append(is_block)
        for fragment in (
            "linear scan",
            "all true and all false",
            "INF sentinel",
            "exact key comparison",
            "rounding changes a reachable branch",
            SIGNED_REMAINDER,
        ):
            assert fragment in prompt
        assert (CPP_RANGE in prompt) == (suffix == ".cpp")
        if is_block:
            assert "int identity" not in prompt and "def identity" not in prompt
            reply = {
                "line": 5,
                "status": "suspect",
                "contract": "ordered interval",
                "reason": "check equality",
            }
        else:
            assert "one vertex and zero edges" in prompt and COST_REVIEW in prompt
            reply = {
                "input": "1\n",
                "line": 5,
                "hypothesis": "test boundary",
                "prediction": "incorrect index",
                "params": {"input_text": "1\n"},
                "cost_note": "logarithmic interval reduction",
            }
        return {"choices": [{"message": {"content": json.dumps(reply)}}]}

    monkeypatch.setattr(model, "_send", send)
    monkeypatch.setattr("harness.model.token", lambda: "unused")
    data, _ = proposal(
        task, "1", model, action, lambda event, **fields: events.append((event, fields))
    )
    assert data == b"1\n"
    assert calls == ([True, False] if action == "hypothesis" else [False])
    assert (
        "cost_review",
        {"pair": "1-1", "estimate": "logarithmic interval reduction"},
    ) in events


@pytest.mark.docker
def test_same_boundary_hypothesis_can_repair_an_invalid_target(tmp_path):
    manifest = tmp_path / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": "1",
                "reference": "ref.py",
                "solutions": {"1": "candidate.py"},
                "statement": "Return the insertion index of x in [1].",
                "grammar": {"kind": "integer", "value": [0, 2]},
                "complete": True,
                "compare": {"kind": "tokens"},
            }
        )
    )
    (tmp_path / "ref.py").write_text(
        "from bisect import bisect_left\nprint(bisect_left([1], int(input())))\n"
    )
    (tmp_path / "candidate.py").write_text("x = int(input())\nprint(0)\n")
    model = Model(budget=4)
    model.replies = {
        "hypothesis:1-1": [
            {
                "line": 2,
                "hypothesis": "missing end position",
                "prediction": "0 instead of 1",
                "params": {"input_text": data},
            }
            for data in ("0\n", "3\n", "2\n")
        ]
    }
    out = tmp_path / "result"
    report = evaluate([manifest], out, tmp_path / "cache", model, "guided", 0, None, 0)
    assert report["found"] == {"1-1": "hypothesis"}
    assert report["model_requests"] == 3
    assert (out / "cases/1-1.in").read_text() == "2\n"
    events = [
        json.loads(line) for line in (out / "events.jsonl").read_text().splitlines()
    ]
    assert [e["verdict"] for e in events if e["event"] == "proposal_feedback"] == [
        "input_violates_grammar"
    ]
