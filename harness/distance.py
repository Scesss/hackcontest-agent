"""Source locations where the sign of a scalar difference can affect a distance."""

import ast
import re
from decimal import Decimal

from .blocks import cpp_nodes

DISTANCE_REVIEW = (
    "Determine what this difference represents. For distance on the number line, "
    "the oracle is abs(a-b): d(a,b)=d(b,a)>=0 and d(a,a)=0. Choose values in "
    "both orders and an equal pair if legal. Trace the final answer; check whether "
    "sorting, a branch or squaring already removes the sign. Preserve the sign for "
    "directed displacement, ordering, slopes and orientation. For cyclic navigation "
    "derive the permitted directions from the statement."
)
PAIR_FORMAT = (
    'For symmetric scalar distance, choose distinct endpoints with "distance_probe":{"a":a,"b":b} '
    "beside the stdin string containing {a} and {b}. The runner will try both orders and equality. "
    "Use quoted decimal strings for nonintegers."
)

CONTEXT = re.compile(
    r"distance|\bdist\w*|\bgap\b|\bnearest\b|absolute difference|\bdelta\b|"
    r"расстоян|разниц|разност|ближайш|отклонен|\|[^|\n]{1,40}[-−][^|\n]{1,40}\|",
    re.IGNORECASE,
)
ABS = {"abs", "fabs", "fabsf", "fabsl", "labs", "llabs"}


def distance_inputs(template, endpoints):
    if not isinstance(template, str) or not all(k in template for k in ("{a}", "{b}")):
        raise ValueError("Distance template needs both {a} and {b}")
    if not isinstance(endpoints, dict):
        raise TypeError("Expected model-selected endpoints")

    def number(key):
        value = endpoints[key]
        if type(value) is int:
            return str(value)
        if isinstance(value, str) and re.fullmatch(
            r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value
        ):
            return value
        raise ValueError("Expected an integer or decimal string for each endpoint")

    a, b = number("a"), number("b")
    if Decimal(a) == Decimal(b):
        raise ValueError("Choose two distinct endpoints")
    return tuple(
        template.replace("{a}", x).replace("{b}", y).encode()
        for x, y in ((a, b), (b, a), (a, a))
    )


def difference_lines(source, suffix, statement):
    if not (CONTEXT.search(statement) or CONTEXT.search(source)):
        return []
    lines = set()
    if suffix == ".py":
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []
        absolute_arguments = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and len(node.args) == 1:
                name = getattr(node.func, "id", None) or getattr(
                    node.func, "attr", None
                )
                if name in ABS:
                    absolute_arguments.add(node.args[0])
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.BinOp, ast.AugAssign))
                and isinstance(node.op, ast.Sub)
                and node not in absolute_arguments
            ):
                lines.add(node.lineno)
    elif suffix.lower() in {".cpp", ".cc", ".cxx", ".c", ".hpp", ".h"}:
        for node in cpp_nodes(source):
            op = node.child_by_field_name("operator")
            if (
                node.type not in {"binary_expression", "assignment_expression"}
                or op is None
                or op.type not in {"-", "-="}
            ):
                continue
            parent = node.parent
            while parent is not None and parent.type == "parenthesized_expression":
                parent = parent.parent
            if (
                parent is not None
                and parent.type == "argument_list"
                and parent.parent is not None
            ):
                function = parent.parent.child_by_field_name("function")
                if (
                    function is not None
                    and function.text.decode().split("::")[-1] in ABS
                ):
                    continue
            lines.add(op.start_point.row + 1)
    return sorted(lines)
