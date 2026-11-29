"""Small correctness checks for common algorithms in contest solutions."""

import io
import re
import tokenize

RECOGNIZE_ALGORITHM = (
    "When you recognize a standard algorithm, name its invariant or precondition and check a common "
    "beginner mistake in the actual initialization, update, stopping rule or caller. "
    "Allow equivalent implementations. Trace a small legal example through the caller and "
    "compare the final answer with the specification. If the invariant holds, inspect the caller."
)

BINARY_REVIEW = (
    "Prioritize the search boundary. State the monotone predicate, interval ([lo,hi) or "
    "[lo,hi]) and result (first true, last true or insertion position). Compare with a "
    "linear scan on legal singleton and two-element ranges. Check both endpoints, equal "
    "keys and duplicates, all true and all false. For an absent target, keep the target "
    "inside its input bounds and choose array values on one side. Trace lo, mid, hi through "
    "the final update: does the interval shrink, and is the returned index valid in the caller?"
)
SEARCH_BOUND = r"\b(?:l|r|lo|hi|lb|rb|low|high|left|right)\b"
BINARY_SIGNAL = (
    r"\b(?:bisect\w*|(?:lower|upper)_bound|binary_search|midpoint)\b|\b(?:mid|middle)\s*=|"
    rf"{SEARCH_BOUND}\s*[+-]\s*{SEARCH_BOUND}\s*\)*\s*(?:/{{1,2}}\s*2|>>\s*1)\b"
)
GCD_SIGNAL = r"\b(?:__gcd|gcd\w*|euclid\w*)\b"
GCD_CONTEXT = rf"{GCD_SIGNAL}|\b(?:нод|евклид\w*)\b|наибольш\w*\s+общ\w*\s+делител"
DIVISOR_SIGNAL = (
    rf"{GCD_SIGNAL}|\b(?:divis(?:or|ib)\w*|primality|factoriz\w*|is_prime|isqrt)\b|"
    r"\b(?:for|while)\b[^\n]*\b(\w+)\s*\*\s*\1\s*<=?"
)
DIVISOR_CONTEXT = (
    rf"{GCD_CONTEXT}|\b(?:divisor\w*|primality|factoriz\w*|prime numbers?)\b|"
    r"\b(?:делител\w*|разложен\w*\s+на\s+множител\w*|прост\w+\s+числ\w*)\b"
)
DIVISOR_BOUNDARIES = (
    "For divisibility or divisor algorithms, first derive the joint upper corner from the "
    "statement. If two independent operands share a maximum U and equality is legal, the "
    "first upper-bound shape is (U,U), followed by one maximum paired with a smaller operand "
    "in both orders. Respect joint restrictions. Also check the greatest legal prime and "
    "perfect square at or below the upper bound. Verify primality exactly, derive the square "
    "using the integer square root, and check its legal neighbors. In a paired divisor scan "
    "trace whether the square root is included and counted once. Compute the work bound for "
    "both programs before choosing the executable test. If the joint boundary is costly, "
    "report the bound in source review and use a smaller case with the same arithmetic shape."
)
GCD_GRID = (
    "For positive operands, use an independent divisor scan on the ordered grid "
    "1 <= a,b <= 100. If a batch cannot contain all pairs, cover both orders, equal "
    "operands, one operand dividing the other, coprime values, and a multi-step case "
    "within the input bounds. Include zeros or negative operands only when allowed."
)

# Each alternative identifies the algorithm; a prerequisite restricts ambiguous operations.
RULES = (
    (
        "Binary search",
        BINARY_SIGNAL,
        None,
        BINARY_REVIEW,
    ),
    (
        "BFS",
        r"\bbfs\b|\.popleft\s*\(|\bqueue\s*<|\.pop_front\s*\(",
        r"\bbfs\b|dist|visit|graph|adj",
        "Does FIFO discovery mark each vertex at enqueue, set the start to zero and assign parent distance + 1? Check input edges, direction and unit weights.",
    ),
    (
        "DFS",
        r"\bdfs\b|\bdepth_first\w*\b",
        None,
        "Trace when a vertex is marked, parent edges, and whether all required components are visited. Try an allowed cycle or disconnected component.",
    ),
    (
        "Dijkstra",
        r"\bdijkstra\w*\b|\b(?:priority_queue|heappop|heappush)\b",
        r"dijkstra|dist|relax",
        "Check nonnegative weights, min-heap order, relaxation and stale entries. Can a later route improve an already discovered vertex?",
    ),
    (
        "Euclid",
        rf"{GCD_SIGNAL}|\b(?:a\s*%\s*b|b\s*%\s*a)\b",
        r"gcd|euclid|\bwhile\s*\(?\s*(?:ost|rem(?:ainder)?|[ab])\b",
        "Trace (a,b) -> (b,a%b) using the old pair. Check the returned variable when the remainder becomes zero. Choose a pair requiring at least two nonzero remainders.",
    ),
    (
        "Dynamic programming",
        r"\b(?:dp|memo|knapsack)\b",
        None,
        "Check the state meaning, base case, legal predecessors, loop order and skipped improvements. Require a difference in the final state.",
    ),
    (
        "Disjoint sets",
        r"\b(?:dsu|union_find|disjoint_set\w*|find_set|union_sets)\b",
        None,
        "Check that union operates on representatives and updates size/count only when two distinct components merge. Try repeating a union.",
    ),
    (
        "Prefix sums",
        r"\b(?:prefix_?sum\w*|prefsum\w*|cumsum)\b",
        None,
        "Check the zero prefix and inclusive versus exclusive endpoints. Trace a singleton range and a range starting at the first element.",
    ),
    (
        "Sorting",
        r"\b(?:sort|sorted|stable_sort)\s*\(",
        None,
        "Check key direction, ties, a strict comparator and whether associated indices move with the keys. Try duplicates only when allowed.",
    ),
)


def algorithm_reviews(source, suffix):
    if suffix == ".py":
        try:
            tokens = tokenize.generate_tokens(io.StringIO(source).readline)
            source = tokenize.untokenize(
                t._replace(string=re.sub(r"[^\n]", " ", t.string))
                if t.type in {tokenize.STRING, tokenize.COMMENT}
                else t
                for t in tokens
            )
        except (tokenize.TokenError, IndentationError):
            return []
    else:
        source = re.sub(
            r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""",
            lambda m: " " + "\n" * m[0].count("\n"),
            source,
            flags=re.DOTALL,
        )
    lines = source.splitlines()
    result = []
    for name, anchors, prerequisite, question in RULES:
        if prerequisite and not re.search(prerequisite, source, re.IGNORECASE):
            continue
        hits = [
            i
            for i, line in enumerate(lines, 1)
            if re.search(anchors, line, re.IGNORECASE)
        ]
        if hits:
            result.append({"algorithm": name, "lines": hits, "check": question})
    return result
