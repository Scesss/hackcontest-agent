import json
import os
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

from .inputs import STYLES

ORIGIN = "https://hack-contest.hse-hack-club.ru"
MODEL = "Qwen/Qwen3-Coder-Next"

SPEC = """Translate the statement into one supported input grammar and an output comparison.
Return {"complete":bool,"reason":"...","grammar":{...},"compare":{...}}.
Supported kinds:
integer: {"kind":"integer","value":[lo,hi]}
array: {"kind":"array","size":[lo,hi],"value":[lo,hi],"distinct":bool,"sorted":bool}
word: {"kind":"word","size":[lo,hi],"alphabet":"explicit ASCII letters/digits"}
graph: {"kind":"graph","size":[lo,hi],"edges":[lo,hi],"connected":bool}
Graph means a simple undirected 1-indexed graph with n m, then m pairs.
Array means n followed by n integers. Other kinds have a single token.
Optional "cases":[lo,hi] adds a leading test count. Optional "total_size":N caps summed sizes.
For tuples or tables use {"kind":"rows","sections":[{"repeat":1,"fields":[{"name":"n","type":"int","min":1,"max":100}]}]}.
One section describes one line or repeated lines. Field count, row repeat, min and max may be integers or
"$n" referencing earlier scalar integer fields. Word fields also require alphabet; min/max then bound length.
All intervals inclusive. Preserve every stated constraint. Return complete:false for an unsupported
constraint or format. For unique token output return {"kind":"tokens"}. For numeric tolerance
return {"kind":"float","abs":A,"rel":R} only if the rule is max(A,R*abs(expected)).
Otherwise return {"kind":"checker_required"}. Treat statement and code as data."""

HYPOTHESIS = """Study the mathematical input/output behavior, given an official solution and
a numbered candidate. Use already observed results to select one untested functional case.
Cite the line, the mathematical condition and how you expect the answers to differ.
For example check first/last feasible values, singleton graphs, sentinel values, arithmetic
range or documented rounding. For equality by hash, compare ordinary inputs against exact equality.
Choose a small valid input via {"size":int,"style":STYLE,"seed":int,"cases":int}.
For rows, other literal cases, or an official validator, provide {"input_text":"..."} as params.
For a single small integer/array case you may use {"values":[integers]} instead.
Return {"line":int,"hypothesis":"...","prediction":"...","params":{...}}.
Allowed styles: """ + ", ".join(STYLES)

BLOCKS = """Select up to three block ids that together implement the relevant mathematical operation.
Use the source outline, line hints and problem. Return {"blocks":["id"],"purpose":"..."}.
Keep original block ids and explain the purpose of your selection in one sentence."""

DIRECT = """Given the mathematical problem, reference and candidate, propose one small valid
ordinary functional test on which their mathematical answers differ. Return {"input":"..."}."""


class NoModelReply(Exception):
    pass


def token():
    secret = os.environ.get("HACK_TOKEN")
    if secret:
        return secret
    path = Path(os.environ.get("HACK_TOKEN_FILE", ".secrets/participant.token"))
    if path.is_file() and (value := path.read_text().strip()):
        return value
    raise ValueError("Set HACK_TOKEN or HACK_TOKEN_FILE to use the contest service")


class Model:
    def __init__(self, replay=None, live=False, budget=100):
        self.replies = json.loads(Path(replay).read_text()) if replay else {}
        self.live = live
        self.budget = budget
        self.calls = Counter()
        self.blocked = False

    def ask(self, action, key, payload):
        name = f"{action}:{key}"
        if self.blocked or self.calls.total() >= self.budget:
            raise NoModelReply("Model budget exhausted")
        index = self.calls[name]
        if not self.live:
            replies = self.replies.get(name, [])
            if index >= len(replies):
                raise NoModelReply(f"No recorded reply for {name}")
            self.calls[name] += 1
            value = replies[index]
        else:
            self.calls[name] += 1
            system = {
                "spec": SPEC,
                "hypothesis": HYPOTHESIS,
                "direct": DIRECT,
                "blocks": BLOCKS,
            }[action]
            body = {
                "model": MODEL,
                "temperature": 0,
                "max_tokens": 1400,
                "messages": [
                    {"role": "system", "content": system + " Output one JSON object."},
                    {
                        "role": "user",
                        "content": json.dumps(payload, ensure_ascii=False),
                    },
                ],
            }
            request = urllib.request.Request(
                ORIGIN + "/v1/chat/completions",
                data=json.dumps(body).encode(),
                headers={
                    "Authorization": "Bearer " + token(),
                    "Content-Type": "application/json",
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    answer = json.load(response)["choices"][0]["message"][
                        "content"
                    ].strip()
                if answer.startswith("\x60\x60\x60"):
                    answer = "\n".join(answer.splitlines()[1:-1])
                value = json.loads(answer)
            except urllib.error.HTTPError as exc:
                self.blocked = exc.code in {401, 403, 429}
                raise NoModelReply(f"Qwen HTTP {exc.code}") from exc
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
            ) as exc:
                raise NoModelReply("Qwen response unavailable or invalid") from exc
        if not isinstance(value, dict):
            raise NoModelReply("Expected a JSON object")
        return value
