"""Modulo operations in contest code and exact integer probes chosen by the model."""

import ast
import math
import re
from decimal import Decimal

from .blocks import cpp_nodes

SIGNED_REMAINDER = (
    "For integer % with a nonzero divisor, Python's nonzero remainder has the divisor's sign. "
    "In C++ with signed operands the quotient truncates toward zero and the nonzero remainder "
    "has the dividend's sign. Example: (-1)%5 is 4 in Python and -1 in C++. Check whether "
    "subtraction can produce a negative intermediate on legal inputs, and which residue the task expects."
)

MODULO_REVIEW = (
    "Trace each remainder to its consumer. If exact membership compares only the residues, "
    "pick a known member x and a distinct legal y=x+k*lcm(all moduli used for that decision). "
    "Use an exact oracle to show their required answers differ. A bucket lookup followed by "
    "full-value equality rules out a collision as a false positive. For gcd, divisibility, cyclic indices "
    "or parity, test exact multiples, their neighbors and wraparound under the stated "
    "semantics. For string prefixes, compare ordinary short names with an exact prefix oracle."
)

PROBE_FORMAT = (
    'To construct exact numeric inputs, include "congruence":{"base":x,"moduli":[m,...],"k":k} '
    "beside the stdin string. Use {shifted} in the string for x+k*lcm(moduli), optionally {base} for x. "
    "Pass very long decimal integers as quoted digit strings."
)


def modulo_sites(source, suffix):
    """Return (original line, divisor expression) pairs, excluding comments and strings."""
    sites = set()
    if suffix == ".py":
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []
        for n in ast.walk(tree):
            if isinstance(n, (ast.BinOp, ast.AugAssign)) and isinstance(n.op, ast.Mod):
                left = n.left if isinstance(n, ast.BinOp) else n.target
                if isinstance(left, ast.JoinedStr) or (
                    isinstance(left, ast.Constant)
                    and isinstance(left.value, (str, bytes))
                ):
                    continue
                divisor = n.right if isinstance(n, ast.BinOp) else n.value
            elif (
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and n.func.id == "divmod"
                and len(n.args) == 2
            ):
                divisor = n.args[1]
            elif (
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and n.func.id == "pow"
            ):
                divisor = (
                    n.args[2]
                    if len(n.args) == 3
                    else next((kw.value for kw in n.keywords if kw.arg == "mod"), None)
                )
                if divisor is None:
                    continue
            else:
                continue
            sites.add((divisor.lineno, ast.unparse(divisor)))
    elif suffix.lower() in {".cpp", ".cc", ".cxx", ".c", ".hpp", ".h"}:
        for n in cpp_nodes(source):
            op = n.child_by_field_name("operator")
            if op is not None and op.type in {"%", "%="}:
                rhs = n.child_by_field_name("right")
                if rhs is not None:
                    sites.add((op.start_point.row + 1, rhs.text.decode()))
    return sorted(sites)


def modulus_definitions(source, sites):
    names = {expr for _, expr in sites if expr.isidentifier()}
    if not names:
        return []
    symbols = "|".join(sorted(map(re.escape, names)))
    pattern = re.compile(
        rf"^\s*(?:#define\s+(?:{symbols})\s+|(?:[\w:]+\s+)*(?:{symbols})\s*=\s*)\d"
    )
    return [
        (i, line.strip())
        for i, line in enumerate(source.splitlines(), 1)
        if pattern.match(line)
    ]


def probe_input(template, recipe):
    if not isinstance(template, str) or "{shifted}" not in template:
        raise ValueError("Expected {shifted} in the stdin template")
    if (
        not isinstance(recipe, dict)
        or not isinstance(recipe.get("moduli"), list)
        or not recipe["moduli"]
    ):
        raise ValueError("Expected one or more positive integer moduli")

    def integer(value):
        if type(value) is int:
            return value
        if isinstance(value, str) and re.fullmatch(r"-?[0-9]+", value):
            return int(Decimal(value))
        raise ValueError("Expected an exact decimal integer")

    base = integer(recipe["base"])
    step = integer(recipe["k"])
    moduli = [integer(m) for m in recipe["moduli"]]
    if not step or min(moduli) < 1:
        raise ValueError("Use a nonzero multiplier and positive moduli")
    shifted = base + step * math.lcm(*moduli)
    return (
        template.replace("{base}", str(Decimal(base)))
        .replace("{shifted}", str(Decimal(shifted)))
        .encode()
    )
