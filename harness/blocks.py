"""A source map with stable, original line numbers for Python and C++."""

import ast
import re
from dataclasses import dataclass
from itertools import pairwise

import tree_sitter_cpp
from tree_sitter import Language, Parser

SHORT = 45
GROUP = 18


@dataclass(frozen=True)
class Block:
    start: int
    end: int
    owner: str
    title: str

    @property
    def id(self):
        return f"L{self.start}-{self.end}"

    def describe(self):
        return {"id": self.id, "scope": self.owner, "starts_with": self.title}


def partition(source, suffix):
    lines = source.splitlines()
    if not lines:
        return []
    # Marks are syntax-node starts. Each line belongs to exactly one resulting block.
    marks = {1}
    scopes = []

    def group(statements):
        last = None
        for start, end, compound in statements:
            if last is None or compound or start - last >= GROUP:
                marks.add(start)
                last = start
            if compound:
                marks.add(end + 1)
                last = None

    if suffix == ".py":
        try:
            root = ast.parse(source)
        except SyntaxError:
            root = None
        if root is not None:
            functions = (ast.FunctionDef, ast.AsyncFunctionDef)
            for node in ast.walk(root):
                if isinstance(node, functions):
                    start = min([node.lineno, *[d.lineno for d in node.decorator_list]])
                    scopes.append((start, node.end_lineno, node.name))
                    marks.update((start, node.end_lineno + 1))
                suite = getattr(node, "body", None)
                if (
                    isinstance(suite, list)
                    and suite
                    and isinstance(suite[0], ast.stmt)
                    and suite[-1].end_lineno - suite[0].lineno >= GROUP
                ):
                    group(
                        (
                            s.lineno,
                            s.end_lineno,
                            isinstance(
                                s, (ast.If, ast.For, ast.While, ast.Match, ast.Try)
                            ),
                        )
                        for s in suite
                    )
    else:
        data = source.encode()
        root = Parser(Language(tree_sitter_cpp.language())).parse(data).root_node
        stack = [root]
        while stack:
            node = stack.pop()
            stack.extend(reversed(node.named_children))
            begin, end = node.start_point.row + 1, node.end_point.row + 1
            if node.type == "function_definition":
                decl = node.child_by_field_name("declarator")
                while (
                    decl is not None
                    and decl.child_by_field_name("declarator") is not None
                ):
                    decl = decl.child_by_field_name("declarator")
                name = (
                    decl.text.decode() if decl is not None else lines[begin - 1].strip()
                )
                scopes.append((begin, end, name))
                marks.update((begin, end + 1))
            if (
                node.type in {"compound_statement", "translation_unit"}
                and end - begin >= GROUP
            ):
                group(
                    (
                        s.start_point.row + 1,
                        s.end_point.row + 1,
                        s.type
                        in {
                            "if_statement",
                            "for_statement",
                            "while_statement",
                            "switch_statement",
                            "do_statement",
                        },
                    )
                    for s in node.named_children
                )

    cuts = sorted({i for i in marks if 1 <= i <= len(lines)} | {len(lines) + 1})
    blocks = []
    for start, stop in pairwise(cuts):
        scope = min(
            ((b - a, name) for a, b, name in scopes if a <= start <= b),
            default=(0, "module"),
        )[1]
        title = next(
            (s.strip()[:110] for s in lines[start - 1 : stop - 1] if s.strip()), ""
        )
        blocks.append(Block(start, stop - 1, scope, title))
    return blocks


def focused_source(source, blocks, selected):
    """Include marked blocks, their signatures, a little global context and named helpers."""
    lines = source.splitlines()
    by_id = {b.id: b for b in blocks}
    chosen = [by_id[key] for key in dict.fromkeys(selected) if key in by_id][:3]
    if not chosen:
        raise ValueError("Model selected no known source block")
    focus = set()
    for b in chosen:
        focus.update(range(b.start, b.end + 1))
    selected_text = "\n".join(lines[i - 1] for i in sorted(focus))
    owners = {b.owner for b in chosen}
    seen_owners = set()
    for b in blocks:
        if b.owner in seen_owners:
            continue
        seen_owners.add(b.owner)
        if b.owner in owners:
            focus.add(b.start)
        elif b.owner == "module":
            focus.update(range(b.start, min(b.end + 1, b.start + 6)))
        elif re.search(r"\b" + re.escape(b.owner) + r"\s*\(", selected_text):
            helpers = [h for h in blocks if h.owner == b.owner]
            focus.update(range(b.start, min(helpers[-1].end + 1, b.start + GROUP)))
    return "\n".join(f"{i}: {lines[i - 1]}" for i in sorted(focus)), focus
