"""Qualify a generated Python input predicate in the contestant sandbox."""

import ast
import hashlib
import math
import tempfile
from itertools import chain
from pathlib import Path

from .contest import write
from .deadline import bounded_timeout
from .inputs import EXPANDED_INPUT_BYTES
from .sandbox import Program

MAX_SOURCE_BYTES = 12 * 1024
REJECTED = 42
PARSER_ERROR = 43
IMPORTS = {
    "bisect",
    "collections",
    "functools",
    "itertools",
    "math",
    "re",
    "string",
    "typing",
}
DISALLOWED = {
    "BaseException",
    "SystemExit",
    "breakpoint",
    "compile",
    "delattr",
    "dir",
    "eval",
    "exec",
    "exit",
    "getattr",
    "globals",
    "help",
    "input",
    "locals",
    "open",
    "print",
    "quit",
    "setattr",
    "vars",
    "builtins",
    "ctypes",
    "importlib",
    "io",
    "multiprocessing",
    "os",
    "pathlib",
    "resource",
    "socket",
    "subprocess",
    "sys",
}
WRAPPER = f"""

import sys as __hc_sys
from builtins import Exception as __hc_exception, len as __hc_len

__hc_data = __hc_sys.stdin.buffer.read({EXPANDED_INPUT_BYTES + 1})
if __hc_len(__hc_data) > {EXPANDED_INPUT_BYTES}:
    __hc_sys.exit({REJECTED})
try:
    __hc_valid = validate(__hc_data)
except __hc_exception:
    __hc_sys.exit({PARSER_ERROR})
if __hc_valid is True:
    __hc_sys.exit(0)
if __hc_valid is False:
    __hc_sys.exit({REJECTED})
__hc_sys.exit({PARSER_ERROR})
"""


def _name_allowed(name):
    return not name.startswith("__") and name not in DISALLOWED


def _safe_import(node):
    if isinstance(node, ast.Import):
        return all(
            item.name in IMPORTS
            and (
                item.asname is None
                or (_name_allowed(item.asname) and item.asname != "validate")
            )
            for item in node.names
        )
    if node.level:
        return False
    if node.module == "__future__":
        return [(item.name, item.asname) for item in node.names] == [
            ("annotations", None)
        ]
    return node.module in IMPORTS and all(
        item.name != "*"
        and not item.name.startswith("_")
        and _name_allowed(item.name)
        and (item.asname is None or _name_allowed(item.asname))
        and (item.asname or item.name) != "validate"
        for item in node.names
    )


def _literal(node):
    if node is None or any(isinstance(item, ast.Call) for item in ast.walk(node)):
        return False
    try:
        ast.literal_eval(node)
        return True
    except (ValueError, TypeError, SyntaxError):
        return False


def _annotation(node):
    allowed = (
        ast.Name,
        ast.Load,
        ast.Attribute,
        ast.Subscript,
        ast.Tuple,
        ast.List,
        ast.Constant,
        ast.BinOp,
        ast.BitOr,
    )
    return node is None or all(isinstance(item, allowed) for item in ast.walk(node))


def _safe_top_level(tree):
    validators = []
    for index, node in enumerate(tree.body):
        if (
            index == 0
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)) and _safe_import(node):
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if (
                all(
                    isinstance(target, ast.Name) and target.id != "validate"
                    for target in targets
                )
                and _literal(node.value)
                and (isinstance(node, ast.Assign) or _annotation(node.annotation))
            ):
                continue
        if not isinstance(node, ast.FunctionDef):
            return False
        if node.name == "validate":
            validators.append(node)
        if (
            node.decorator_list
            or node.type_params
            or not all(
                _literal(x)
                for x in (
                    *node.args.defaults,
                    *(d for d in node.args.kw_defaults if d is not None),
                )
            )
            or not _annotation(node.returns)
            or not all(
                _annotation(arg.annotation)
                for arg in ast.walk(node.args)
                if isinstance(arg, ast.arg)
            )
        ):
            return False
    if len(validators) != 1:
        return False
    args = validators[0].args
    return len(args.posonlyargs) + len(args.args) == 1 and not any(
        (args.defaults, args.kwonlyargs, args.vararg, args.kwarg)
    )


def _wrapped_source(source):
    if not isinstance(source, str):
        return None
    try:
        raw = source.encode()
        if not 0 < len(raw) <= MAX_SOURCE_BYTES:
            return None
        tree = ast.parse(source)
        if not _safe_top_level(tree):
            return None
        top_level = {id(node) for node in tree.body}
        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.Global, ast.Nonlocal)):
                return None
            if (
                isinstance(node, (ast.Import, ast.ImportFrom))
                and id(node) not in top_level
            ):
                return None
            if isinstance(node, ast.Name) and not _name_allowed(node.id):
                return None
            if isinstance(node, ast.Attribute) and (
                node.attr.startswith("_") or not _name_allowed(node.attr)
            ):
                return None
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef)
            ) and not _name_allowed(node.name):
                return None
            if isinstance(node, ast.arg) and not _name_allowed(node.arg):
                return None
        # Parse and run with the same encoding even when the proposal has a cookie.
        wrapped = ("# coding: utf-8\n" + source.rstrip() + WRAPPER).encode()
        compile(wrapped, "learned-validator.py", "exec")
        return wrapped
    except (SyntaxError, UnicodeError, ValueError, RecursionError):
        return None


def build_learned_validator(
    source: str,
    samples: list[bytes],
    directory: Path,
    cache: Path,
    *,
    seconds: float,
    deadline: float | None = None,
) -> Program | None:
    """Require every published sample and rejection of format-independent junk."""
    wrapped = _wrapped_source(source)
    if (
        wrapped is None
        or not samples
        or type(seconds) not in (int, float)
        or not math.isfinite(seconds)
        or not 0 < seconds <= 60
        or any(
            not isinstance(sample, bytes) or not 0 < len(sample) <= EXPANDED_INPUT_BYTES
            for sample in samples
        )
    ):
        return None
    positive = tuple(dict.fromkeys(samples))
    negative = (b"", b" \t\n", b"\x00", b"\xff", positive[0] + b"\x00")
    try:
        bounded_timeout(seconds, deadline)
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as staging:
            path = Path(staging) / "validator.py"
            path.write_bytes(wrapped)
            program = Program(path, cache)
            accepted = ((data, ("ok", 0)) for data in positive)
            rejected = ((data, ("runtime_error", REJECTED)) for data in negative)
            for data, expected in chain(accepted, rejected):
                result = program.run(data, bounded_timeout(seconds, deadline))
                if (
                    (result.status, result.code) != expected
                    or result.output
                    or result.detail
                ):
                    return None
        bounded_timeout(seconds, deadline)
    except (OSError, RuntimeError, ValueError):
        return None
    digest = hashlib.sha256(wrapped).hexdigest()
    target = directory / f"{digest}.py"
    write(target, wrapped)
    return Program(target, cache)
