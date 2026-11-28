"""Prepare Python and C++ sources for review while keeping original line numbers."""

import io
import re
import tokenize
from bisect import bisect_left, bisect_right

# Preprocessor directives can contain both string literals and real comments.
# Scan preprocessing tokens before interpreting directives or expanding macros.
CPP_TOKENS = re.compile(
    r"""(?mxs)
        ^[\t ]*\#[\t ]*(?:include|include_next)[\t ]*<[^>\n]+>
      | \b(?:u8|[uUL])?R"(?P<delimiter>[^\s()\\]{0,16})\(.*?\)(?P=delimiter)"
      | "(?:\\.|[^"\\\n])*" | '(?:\\.|[^'\\\n])*'
      | (?:[0-9]|\.[0-9])(?:[\w.]|'\w|(?<=[eEpP])[+-])*
      | (?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))
    """
)


def _cpp_without_comments(source):
    # Backslash-newline splicing precedes comment recognition in C++. Map the
    # logical offsets back to the original, including multiline // comments.
    splices = [m.start() - 2 * i for i, m in enumerate(re.finditer(r"\\\n", source))]
    logical = source.replace("\\\n", "")
    chunks = []
    previous = 0
    for token in CPP_TOKENS.finditer(logical):
        if token.lastgroup != "comment":
            continue
        start = token.start() + 2 * bisect_right(splices, token.start())
        end = token.end() + 2 * bisect_left(splices, token.end())
        newlines = source.count("\n", start, end)
        newline = "\n"
        if newlines:
            line_start = logical.rfind("\n", 0, token.start()) + 1
            if logical[line_start : token.start()].lstrip().startswith("#"):
                # A comment inside a macro can span physical lines without ending the directive.
                newline = "\\\n"
        chunks.extend((source[previous:start], " ", newline * newlines))
        previous = end
    return "".join([*chunks, source[previous:]])


def read_model_source(path):
    source = path.read_text()
    if path.suffix.lower() != ".py":
        return _cpp_without_comments(source)

    lines = source.split("\n")
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT:
                row, column = token.start
                lines[row - 1] = lines[row - 1][:column]
    except (tokenize.TokenError, SyntaxError) as exc:
        raise ValueError(f"Could not tokenize Python source {path.name}") from exc
    return "\n".join(lines)
