"""Short, line-anchored questions about the mathematical contract."""

import re

from .blocks import SHORT, focused_source, partition

QUESTIONS = (
    (
        r"\b(?:INF|inf|INT_MAX|LLONG_MAX|numeric_limits)\b",
        "Can a valid answer equal the sentinel? Compare its range with the constraints.",
    ),
    (
        r"\b(?:bisect\w*|(?:lower|upper)_bound|mid|middle)\b",
        "Which valid endpoint should be returned when there is only one feasible value?",
    ),
    (
        r"\b(?:double|float|round|epsilon|EPS)\b",
        "What rounding rule or tolerance does the output specification use here?",
    ),
    (
        r"\b(?:dfs|bfs|adj|adjacency|neighbors)\b",
        "What is the mathematical result on an allowed one-vertex or edge-free graph?",
    ),
    (
        r"\b(?:hash|rolling_hash|unordered_set|unordered_map)\b",
        "Which equality is required? Compare ordinary small inputs with exact equality.",
    ),
    (
        r"\b(?:int32_t|int64_t|long long|int)\b.*[+*]|[+*]=\s*\w+",
        "What are the mathematical bounds of the computed value, including intermediates?",
    ),
    (
        r"\b(?:max|min)\s*\(|\bbest\s*=",
        "Is the empty choice allowed by the statement? Is the initial value feasible?",
    ),
)


def hints(source):
    lines = source.splitlines()
    result = []
    for pattern, question in QUESTIONS:
        matches = [i for i, line in enumerate(lines, 1) if re.search(pattern, line)]
        if matches:
            result.append({"lines": matches[:3], "question": question})
    return result


def proposal(task, sid, model, action, log):
    pair = f"{task.id}-{sid}"
    source = task.paths[sid].read_text()
    numbered = "\n".join(
        f"{i}: {line}" for i, line in enumerate(source.splitlines(), 1)
    )
    payload = {
        "statement": task.statement,
        "reference": task.reference_path.read_text(),
        "candidate": numbered,
        "grammar": task.grammar.spec if task.grammar else None,
    }
    if action == "hypothesis":
        anchors = hints(source)
        payload.update(
            hints=anchors,
            observations=task.history[sid][-6:],
            prior_hypotheses=sorted(task.hypotheses[sid]),
        )
        if len(source.splitlines()) > SHORT:
            blocks = partition(source, task.paths[sid].suffix)
            if len(blocks) > 1:
                if sid not in task.focus:
                    routing = model.ask(
                        "blocks",
                        pair,
                        {
                            "statement": task.statement,
                            "blocks": [b.describe() for b in blocks],
                            "hints": anchors,
                        },
                    )
                    chosen = routing.get("blocks")
                    if not isinstance(chosen, list) or not all(
                        isinstance(x, str) for x in chosen
                    ):
                        raise ValueError("Expected source block IDs")
                    text, visible = focused_source(source, blocks, chosen)
                    task.focus[sid] = (text, visible)
                    log(
                        "block_selection",
                        pair=pair,
                        blocks=chosen,
                        purpose=routing.get("purpose", ""),
                    )
                payload["candidate"], visible = task.focus[sid]
                payload["outline"] = [b.describe() for b in blocks]
            else:
                visible = range(1, len(source.splitlines()) + 1)
        else:
            visible = range(1, len(source.splitlines()) + 1)
    reply = model.ask(action, pair, payload)
    if action == "direct":
        return reply["input"].encode(), reply
    explanation = reply["hypothesis"].strip()
    line = reply["line"]
    if (
        type(line) is not int
        or line not in visible
        or not explanation
        or not reply["prediction"].strip()
    ):
        raise ValueError("Expected a source line, hypothesis and predicted difference")
    if explanation in task.hypotheses[sid]:
        return None, reply
    task.hypotheses[sid].add(explanation)
    log("hypothesis", pair=pair, reply=reply)
    params = reply["params"]
    if "input_text" in params:
        data = params["input_text"].encode()
        return data, reply
    if "values" in params and task.grammar:
        return task.grammar.literal(params["values"]), reply
    if not task.grammar:
        return None, reply
    seed = params["seed"] if params["style"] == "random" else params.get("seed", 0)
    return task.grammar.case(
        params["size"], params["style"], seed, params.get("cases")
    ), reply
