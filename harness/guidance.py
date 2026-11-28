"""Short, line-anchored questions about the mathematical contract."""

import ast
import re

from .algorithms import algorithm_reviews
from .blocks import SHORT, focused_source, partition, review_units
from .distance import DISTANCE_REVIEW, PAIR_FORMAT, difference_lines, distance_inputs
from .modular import (
    MODULO_REVIEW,
    PROBE_FORMAT,
    SIGNED_REMAINDER,
    modulo_sites,
    modulus_definitions,
    probe_input,
)
from .review_tree import decision_routes, visible_routes
from .source import read_model_source

FLOAT_REVIEW = (
    "Check whether rounding changes a reachable branch and the final answer. "
    "For nonnegative integers compare a with b*b in wide/exact arithmetic. For a perfect "
    "square test use r=isqrt(a) and verify r*r==a; "
    "sqrt(a)==b may round a nearby nonsquare to b. At a==c on computed reals, trace "
    "mathematically equal values produced by different expressions and nearby unequal values. "
    "If the specification defines closeness, check abs(a-c) on both sides of its threshold. "
    "Choose absolute and relative tolerances from the specification. Preserve exact integer predicates. "
    "ULP spacing grows with magnitude (binary64 loses consecutive integers above 2^53). "
    "Cancellation, reciprocal division and different evaluation orders also matter at ordinary "
    "magnitudes. Re-evaluate the same code's predicates with exact arithmetic to distinguish rounding from "
    "an algorithmic mistake. Use finite values within the statement bounds."
)

GRAPH_REVIEW = (
    "Trace a graph with one vertex and zero edges if the statement permits it. Check "
    "minimum edge count and distinct-endpoint requirements first. Check adjacency "
    "initialization, vertex indexing and the expected distance from a vertex to itself. "
    "For arbitrary vertex labels, relabel edges and designated vertices together."
)
CPP_RANGE = (
    "For C++ integer arithmetic derive bounds at each operation. Check operand types after "
    "promotion and mixed signed/unsigned conversion, multiplication or addition before widening "
    "and narrowing on assignment. Unsigned arithmetic wraps modulo its type's range. Signed "
    "overflow has undefined behavior. Compare the mathematical result with an exact integer oracle."
)
QUESTIONS = (
    (
        (
            r"(?i)\b(?:inf|infinity|int_max|llong_max|size_max|numeric_limits)\b|"
            r"(?:==|\.resize\([^,\n]+,)\s*(?:1e\+?\d+|10\s*\*\*\s*\d+|1[0_]{4,})\b"
        ),
        (
            "Derive the largest reachable finite value from the constraints. Can it equal or exceed "
            "the INF sentinel? Check unreachable states and whether arithmetic uses a sentinel as a value."
        ),
    ),
    (
        r"(?i)\b(?:dfs|bfs|adj|adjacency|graph|edges|neighbors)\b",
        GRAPH_REVIEW,
    ),
    (
        r"(?i)\b(?:\w*hash\w*|unordered_set|unordered_map)\b",
        (
            "Does a matching hash establish equality or only select a bucket for exact key comparison? "
            "Check equality against the original values. A collision in a container that compares keys is expected."
        ),
    ),
    (
        r"\b(?:max|min)\s*\(|\bbest\s*=",
        "Is the empty choice allowed by the statement? Is the initial value feasible?",
    ),
)


FLOAT_NAME = re.compile(
    r"\b(?:double|float|sqrt[fl]?|hypot[fl]?|fabs[fl]?|abs_tol|isclose|epsilon|eps|round)\b",
    re.IGNORECASE,
)


def float_lines(source, suffix):
    if suffix == ".py":
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []
        return sorted(
            {
                node.lineno
                for node in ast.walk(tree)
                if (
                    isinstance(node, (ast.BinOp, ast.AugAssign))
                    and isinstance(node.op, ast.Div)
                )
                or (isinstance(node, ast.Constant) and isinstance(node.value, float))
                or (isinstance(node, ast.Name) and FLOAT_NAME.fullmatch(node.id))
                or (isinstance(node, ast.Attribute) and FLOAT_NAME.fullmatch(node.attr))
            }
        )
    # Preserve source line numbers when discarding comments and quoted text.
    code = re.sub(
        r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""",
        lambda m: " " + "\n" * m[0].count("\n"),
        source,
        flags=re.DOTALL,
    )
    literal = re.compile(r"\b\d+\.\d*|(?<!\w)\.\d+|\b\d+[eE][+-]?\d")
    return [
        i
        for i, line in enumerate(code.splitlines(), 1)
        if FLOAT_NAME.search(line) or literal.search(line)
    ]


def hints(source, suffix=""):
    lines = source.splitlines()
    result = []
    for pattern, question in QUESTIONS:
        matches = [i for i, line in enumerate(lines, 1) if re.search(pattern, line)]
        if matches:
            result.append({"lines": matches[:3], "question": question})
    floating = float_lines(source, suffix)
    if floating:
        # A comparison often consumes the rounded value on the following line.
        nearby = {i + offset for i in floating for offset in (0, 1)}
        branches = [
            i
            for i in sorted(nearby)
            if i <= len(lines)
            and re.match(r"\s*(?:if|elif|while)\b", lines[i - 1])
            and re.search(r"[<>=!]=|[<>]", lines[i - 1])
        ]
        operations = [
            i for i in floating if re.search(r"[*/]|\bsqrt\w*\s*\(", lines[i - 1])
        ]
        anchors = list(dict.fromkeys([*branches[:2], *operations, *floating]))[:3]
        result.append({"lines": anchors, "question": FLOAT_REVIEW})
    return result


def independent_reviews(task, sid, model, source, payload, log):
    from .model import NoModelReply, decimal_io_review

    pair = f"{task.id}-{sid}"
    lines = source.splitlines()
    units, declarations = review_units(source, task.paths[sid].suffix)
    if len(units) < 2:
        return range(1, len(lines) + 1)
    reports = task.reviews.setdefault(sid, {})
    decimal_hint = decimal_io_review(task.statement)
    goal = (
        re.split(
            r"(?im)^#{1,6}\s+(?:формат ввода|входные данные|input(?: format)?|примеры?|examples?)\s*$",
            task.statement,
            maxsplit=1,
        )[0].strip()
        or task.statement
    )
    output = re.search(
        r"(?ims)^#{1,6}[ \t]+(?:формат вывода|выходные данные|output(?: format)?)[ \t]*\n(.*?)(?=^#{1,6}[ \t]|\Z)",
        task.statement,
    )
    if output and output[0].strip() not in goal:
        goal += "\n" + output[0].strip()
    if payload.get("output_comparison"):
        goal += f"\nOutput comparison: {payload['output_comparison']}"
    search_lines = {
        line
        for check in payload.get("algorithm_checks", ())
        if check["algorithm"] == "Binary search"
        for line in check["lines"]
    }
    # Review the search loop even when only one block fits before synthesis.
    for unit in sorted(
        units, key=lambda u: not any(u.start <= i <= u.end for i in search_lines)
    ):
        if unit.id in reports:
            continue
        if model.budget - model.calls.total() < 2:
            break  # Reserve a request for the whole-program hypothesis.
        request = {
            "goal": goal,
            "scope": unit.owner,
            "language": payload["language"],
            "block": unit.id,
            "declarations": declarations,
            "code": "\n".join(
                f"{i}: {lines[i - 1]}" for i in range(unit.start, unit.end + 1)
            ),
        }
        local_sites = [
            site
            for site in payload.get("remainder_sites", [])
            if unit.start <= site[0] <= unit.end
        ]
        if local_sites:
            request["remainder_sites"] = local_sites
            extra = [
                f"{i}: {text}"
                for i, text in modulus_definitions(source, local_sites)
                if not unit.start <= i <= unit.end
            ]
            request["declarations"] = "\n".join(filter(None, [declarations, *extra]))
        if any(
            unit.start <= i <= unit.end for i in payload.get("difference_lines", ())
        ):
            request["distance_review"] = DISTANCE_REVIEW
        checks = [
            f"{r['algorithm']}: {r['check']}"
            for r in payload.get("algorithm_checks", ())
            if any(unit.start <= i <= unit.end for i in r["lines"])
        ]
        checks.extend(
            hint["question"]
            for hint in payload.get("hints", ())
            if any(unit.start <= i <= unit.end for i in hint["lines"])
        )
        if checks:
            request["review_questions"] = checks
        routes = visible_routes(
            [route for route in payload.get("review_routes", ()) if route["lines"]],
            range(unit.start, unit.end + 1),
            functional_limit=2,
            static_limit=1,
        )
        if routes:
            request["review_routes"] = routes
        if decimal_hint:
            request["decimal_io_review"] = decimal_hint
        try:
            note = model.ask("block_review", f"{pair}:{unit.id}", request)
        except NoModelReply as exc:
            log(
                "block_review_unavailable",
                pair=pair,
                block=unit.id,
                detail=str(exc),
                model_reason=exc.reason,
            )
            if model.blocked:
                raise
            continue
        line = note.get("line")
        if (
            note.get("status") not in ("ok", "suspect", "unclear")
            or type(line) is not int
            or not unit.start <= line <= unit.end
            or not all(
                isinstance(note.get(k), str) and note[k].strip()
                for k in ("contract", "reason")
            )
        ):
            log("block_review_invalid", pair=pair, block=unit.id)
            continue
        report = {k: note[k] for k in ("status", "line", "contract", "reason")}
        if note.get("partial_reason") is True:
            report["partial_reason"] = True
        reports[unit.id] = report
        log("block_review", pair=pair, block=unit.id, scope=unit.owner, **report)
    payload["block_reviews"] = [
        {"block": u.id, "scope": u.owner, **reports[u.id]}
        for u in units
        if u.id in reports
    ]
    payload["unreviewed_blocks"] = [u.id for u in units if u.id not in reports]
    if len(lines) > SHORT and reports:
        priority = {"suspect": 0, "unclear": 2, "ok": 3}
        ordered = sorted(
            units,
            key=lambda u: priority[reports[u.id]["status"]] if u.id in reports else 1,
        )
        suspects = [
            u for u in ordered if reports.get(u.id, {}).get("status") == "suspect"
        ]
        _, visible = focused_source(
            source, units, [u.id for u in (suspects or ordered)[:3]]
        )
        # The synthesis can cite any reviewed line, including a caller outside the focus.
        visible.update(
            i
            for r in reports.values()
            for i in range(max(1, r["line"] - 1), min(len(lines), r["line"] + 1) + 1)
        )
        payload["candidate"] = "\n".join(
            f"{i}: {lines[i - 1]}" for i in sorted(visible)
        )
        return visible
    return range(1, len(lines) + 1)


def proposal(task, sid, model, action, log):
    pair = f"{task.id}-{sid}"
    source = read_model_source(task.paths[sid])
    suffix = task.paths[sid].suffix.lower()
    numbered = "\n".join(
        f"{i}: {line}" for i, line in enumerate(source.splitlines(), 1)
    )
    reference = read_model_source(task.reference_path)
    payload = {
        "statement": task.statement,
        "reference": "\n".join(
            f"A{i}: {line}" for i, line in enumerate(reference.splitlines(), 1)
        ),
        "reference_language": (
            "Python" if task.reference_path.suffix.lower() == ".py" else "C++"
        ),
        "candidate": numbered,
        "grammar": task.grammar.spec if task.grammar else None,
        "language": "Python" if suffix == ".py" else "C++",
    }
    if getattr(task, "rule", None):
        payload["output_comparison"] = (
            "task-specific checker"
            if getattr(task, "checker", None)
            else task.rule.get("kind")
        )
    sites = modulo_sites(source, task.paths[sid].suffix)
    observations = task.history[sid] if action == "hypothesis" else ()
    if sites:
        payload.update(
            remainder_sites=sites,
            modulus_definitions=modulus_definitions(source, sites),
            modular_review=f"{MODULO_REVIEW} {SIGNED_REMAINDER} {PROBE_FORMAT}",
        )
    differences = difference_lines(source, task.paths[sid].suffix, task.statement)
    if differences:
        payload.update(
            difference_lines=differences,
            distance_review=DISTANCE_REVIEW + " " + PAIR_FORMAT,
        )
    checks = algorithm_reviews(source, task.paths[sid].suffix)
    if checks:
        payload["algorithm_checks"] = checks
    anchors = hints(source, suffix)
    if (
        (payload["grammar"] or {}).get("kind") == "graph"
        or re.search(r"(?i)\b(?:граф\w*|вершин\w*|graph|vertices)\b", task.statement)
    ) and not any(h["question"] == GRAPH_REVIEW for h in anchors):
        anchors.append({"lines": [], "question": GRAPH_REVIEW})
    if action == "direct" and any(h["question"] == FLOAT_REVIEW for h in anchors):
        payload["precision_review"] = FLOAT_REVIEW
        anchors = [h for h in anchors if h["question"] != FLOAT_REVIEW]
    if anchors:
        payload["hints"] = anchors
    observations = observations[-6:]
    routes = decision_routes(
        source, observations, statement=task.statement, suffix=suffix
    )
    if getattr(model, "functional_only", False):
        routes = [route for route in routes if route["mode"] == "functional"]
    if routes:
        payload["review_routes"] = routes
    visible = None
    if action == "hypothesis":
        payload.update(
            observations=observations,
            prior_hypotheses=sorted(task.hypotheses[sid]),
        )
        if getattr(task, "known_failure", False):
            payload["known_failure"] = True
        if model.supports_block_reviews(pair):
            visible = independent_reviews(task, sid, model, source, payload, log)
        elif len(source.splitlines()) > SHORT:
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
                            "algorithm_checks": checks,
                            "review_routes": visible_routes(routes),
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
        if getattr(model, "functional_only", False) and routes:
            lines = source.splitlines()
            anchors = {
                line
                for route in routes[:2]
                for anchor in route["lines"][:3]
                for line in range(max(1, anchor - 1), min(len(lines), anchor + 1) + 1)
            }
            if not anchors.issubset(visible):
                visible = set(visible) | anchors
                payload["candidate"] = "\n".join(
                    f"{i}: {lines[i - 1]}" for i in sorted(visible)
                )
    if routes:
        payload["review_routes"] = visible_routes(routes, visible)
    reply = model.ask(action, pair, payload)
    if action == "hypothesis" and getattr(model, "functional_only", False):
        shown = payload.get("review_routes", ())
        if reply.get("review_path") not in [route["path"] for route in shown]:
            # Keep feedback tied to a real, unambiguous source anchor when the model
            # forgets its branch. An explicit null marks an independent hypothesis.
            if "review_path" in reply:
                reply.pop("review_path")
            else:
                line = reply.get("line")
                anchored = [route["path"] for route in shown if line in route["lines"]]
                if type(line) is int and len(anchored) == 1:
                    reply["review_path"] = anchored[0]
    cost_note = reply.get("cost_note")
    if log and isinstance(cost_note, str) and cost_note.strip():
        log("cost_review", pair=pair, estimate=cost_note)
    if action == "direct":
        if "distance_probe" in reply:
            return distance_inputs(reply["input"], reply["distance_probe"]), reply
        if "congruence" in reply:
            return probe_input(reply["input"], reply["congruence"]), reply
        return reply["input"].encode(), reply
    if reply.get("status") == "no_case":
        reason = reply.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A no_case reply needs a brief reason")
        observation = {"verdict": "no_case", "reason": reason}
        path = reply.get("review_path")
        if isinstance(path, str):
            observation["review_path"] = path
        task.history[sid].append(observation)
        log("review_without_input", pair=pair, **observation)
        return None, reply
    explanation = reply.get("hypothesis")
    prediction = reply.get("prediction")
    line = reply.get("line")
    invalid_line = type(line) is not int or line not in visible
    invalid_text = not all(
        isinstance(text, str) and text.strip() for text in (explanation, prediction)
    )
    if invalid_line or invalid_text:
        if getattr(model, "functional_only", False):
            observation = {
                "verdict": "invalid_source_line"
                if invalid_line
                else "invalid_hypothesis_shape"
            }
            task.history[sid].append(observation)
            log("proposal_feedback", pair=pair, **observation)
        raise ValueError("Expected a source line, hypothesis and predicted difference")
    explanation = explanation.strip()
    # A corrected input can test the same hypothesis. The runner deduplicates by input bytes.
    params = reply["params"]
    if "distance_probe" in params:
        data = distance_inputs(params["input_text"], params["distance_probe"])
    elif "congruence" in params:
        data = probe_input(params["input_text"], params["congruence"])
    elif "input_text" in params:
        data = params["input_text"].encode()
    elif "values" in params and task.grammar:
        data = task.grammar.literal(params["values"])
    elif task.grammar:
        seed = params["seed"] if params["style"] == "random" else params.get("seed", 0)
        data = task.grammar.case(
            params["size"], params["style"], seed, params.get("cases")
        )
    else:
        data = None
    task.hypotheses[sid].add(explanation)
    log("hypothesis", pair=pair, reply=reply)
    return data, reply
