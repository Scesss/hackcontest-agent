"""Route mathematical correctness reviews from evidence in the source."""

import re
from dataclasses import dataclass

from .algorithms import (
    BINARY_REVIEW,
    BINARY_SIGNAL,
    DIVISOR_BOUNDARIES,
    DIVISOR_CONTEXT,
    DIVISOR_SIGNAL,
    GCD_CONTEXT,
    GCD_GRID,
    GCD_SIGNAL,
)


@dataclass(frozen=True)
class Branch:
    name: str
    patterns: tuple[str, ...]
    question: str = ""
    children: tuple["Branch", ...] = ()
    static: bool = False
    context: str = ""
    priority: int = 0
    suffixes: tuple[str, ...] = ()
    timing: bool = False


TOURNAMENT_CONTEXT = r"\b(?:tournament|round[ -]robin|турнир\w*)\b"


TREE = (
    Branch(
        "integer evaluation",
        (),
        suffixes=(".cpp", ".cc", ".cxx", ".c", ".hpp", ".h"),
        children=(
            Branch(
                "product-as-sign-test",
                (r"\b(?:if|while)\s*\([^;\n]*\b\w+\s*\*\s*\w+\s*\)*\s*[<>]=?\s*0\b",),
                "If a*b is used only to decide whether the loop continues, write out the intended sign conditions for zero, mixed signs and both operands of the same sign. "
                "The exact test a*b>0 in integers is (a>0 && b>0) || (a<0 && b<0). "
                "Identify the type of a*b before comparison. For nonnegative operands and b>0, checking a<=MAX_OF_TYPE/b establishes whether the mathematical product fits without computing it in that type. "
                "If both inputs must be positive, express that directly as two tests. Report a signed product outside its type as a static arithmetic defect; its wrapped value is not a valid C++ prediction.",
                static=True,
                priority=6,
            ),
            Branch(
                "widening-after-operation",
                (
                    r"(?:\b(?:long\s+long|u?int64_t)\s+\w+\s*=|static_cast\s*<\s*(?:long\s+long|u?int64_t)\s*>)[^;\n]*(?:\w\s*\*\s*\w|\w\s*\+\s*\w)",
                ),
                "Inspect each operand on the right-hand side. A wide destination or a cast around the whole expression happens after evaluating the product or sum. "
                "Check whether an operand is wide before evaluation, as in 1LL*a*b. Bound each intermediate separately, including sums or products evaluated before later division. "
                "The exact mathematical result comes from widened or arbitrary-precision arithmetic.",
                static=True,
                priority=5,
            ),
        ),
    ),
    Branch(
        "floating predicates",
        (),
        children=(
            Branch(
                "square-root-equality",
                (
                    r"\bsqrt[fl]?\s*\([^;\n]*(?:==|!=)|(?:==|!=)\s*(?:[\w.]+::|math\.)?sqrt[fl]?\s*\(",
                ),
                "For an integer square predicate sqrt(n)==k, first check n>=0 and k>=0. The exact condition is n==k*k, with multiplication widened before it is evaluated in C++. "
                "Use math.isqrt(n) and square the result for the oracle when k is implicit. Inspect a legal exact square and its neighboring nonsquares, especially where conversion to binary64 collapses adjacent integers or the rounded square root falls on k. "
                "Compute both predicates on the same operand and trace the resulting branch. If the rounded predicate agrees there, choose a different operand.",
                priority=6,
            ),
            Branch(
                "square-root-floor",
                (
                    r"(?:\b(?:int|floor|round)\s*\(|\(\s*int\s*\))\s*(?:std::|math\.)?sqrt\s*\(",
                ),
                "If the code converts a floating square root to an integer, first establish the required rounding direction. "
                "For a floor oracle use the integer r satisfying r*r<=n<(r+1)*(r+1). Inspect the legal values just below, at and above a square. "
                "Trace whether the computed root is rounded across an integer boundary before conversion and whether that changes the result.",
                priority=5,
            ),
            Branch(
                "computed-equality",
                (r"\b(?:double|float)\b|\b(?:sqrt|hypot|pow)\s*\(", r"(?:==|!=)"),
                "Identify the two expressions feeding equality and evaluate them in exact arithmetic on a legal example. "
                "For mathematically equal values reached by different operation orders, compare the actual floating outputs and which side of equality they take. "
                "Also test distinct values close to a scale-dependent rounding boundary. A mixed integer-float comparison can be exact when both values are representable, so demonstrate changed operands. "
                "For a stated tolerance compare using that exact absolute or relative threshold. Trace the predicate through to stdout.",
                priority=2,
            ),
            Branch(
                "printed-precision",
                (r"\bsetprecision\s*\(|%\.\d+[fg]|:\.\d+[fg]",),
                "Compare the value parsed from stdout with an exact or higher-precision oracle under the stated tolerance. "
                "Without fixed formatting, setprecision counts significant digits. With fixed formatting it counts decimal places. "
                "Trace a legal finite value away from zero where the printed rounding step can exceed the absolute tolerance.",
                priority=6,
            ),
        ),
    ),
    Branch(
        "geometry",
        (r"\b(?:cross(?:_?prod(?:uct)?)?|orient(?:ation)?|polygon|ray)\b",),
        children=(
            Branch(
                "input-order",
                (r"\b(?:sort|sorted|lower_bound|midpoint)\s*\(",),
                "If a polygon is already given in edge order, write down its original neighbor pairs before sorting. "
                "A cyclic rotation or reversal preserves those pairs, while arbitrary permutations may define a different polygon from the same points. "
                "Trace which two vertices the sorted sector search uses as its closing edge. Look for a simple concavity where these two rays become neighbors after sorting but the joining segment was not an input edge. "
                "Choose a point strictly inside the indentation, away from boundaries. Count crossings of the original edges and separately evaluate the triangle or sector predicate against the sorted edge. Keep the point only if the two decisions differ.",
                priority=5,
            ),
            Branch(
                "boundary",
                (r"(?:<=|>=|==)\s*0",),
                "Trace a point on a vertex, within an edge and on the extension of that edge. Check both orientation and segment bounds.",
            ),
        ),
    ),
    Branch(
        "search",
        (BINARY_SIGNAL,),
        children=(
            Branch("monotone-interval", (), BINARY_REVIEW),
            Branch(
                "search-ceiling",
                (r"\b(?:hi|high|right|upper\w*|r|rb)\s*=\s*\d",),
                "Derive a search ceiling from the full legal domain and the actual units of the predicate. "
                "If the ceiling is a constant, check whether a small number of legal wide-spaced records has an optimum above it. "
                "Compare the optimum using exact arithmetic when possible. For a two-color threshold graph, "
                "sort the exact pair thresholds and track when the first odd cycle makes the graph infeasible.",
                priority=5,
            ),
            Branch(
                "value-and-certificate",
                (r"\b(?:\w*color\w*|witness\w*|assignment\w*|chosen|selected)\b",),
                "Trace both the accepted value and its certificate across the last feasible and infeasible iterations. "
                "Check whether a rejected iteration writes partial choices into the buffer the program prints. "
                "Validate the printed certificate at the printed value even if the scalar optimum agrees. "
                "Accept different choices that satisfy the same constraints. "
                "For two-way assignments, enumerate all assignments on a tiny instance and check every required pair.",
                priority=6,
            ),
        ),
    ),
    Branch(
        "recursive merge",
        (r"\b(?:\w*merge\w*|sort_)\s*\(", r"\b(?:len|mid\w*)\b|//\s*2|/\s*2\b"),
        context=r"\bmerge sort\b|сортировк\w*\s+слиянием",
        children=(
            Branch(
                "split-and-buffer-invariants",
                (),
                "Record each child range with its own bounds and check that the next two ranges partition it exactly. "
                "Inspect an empty input, a pair in reverse order, and unequal child sizes inside recursion. "
                "If a split uses the other child's length, choose lengths whose split indices actually differ and verify the base case does not bypass the split. "
                "When arrays alternate roles, trace where each child writes and where the parent reads. For a stale read, ensure sorting changes an element that the parent then consumes. "
                "Verify length, multiset and order separately against a direct sort.",
                priority=6,
            ),
        ),
    ),
    Branch(
        "binary-tree validation",
        (
            r"\b(?:tree\w*|\w*node\w*|inorder)\b",
            r"\b(?:key|value)\b",
            r"\b(?:left|right)\b",
        ),
        context=r"red.black|красно.черн\w*|binary.search.tree|дерево поиска",
        children=(
            Branch(
                "ancestor-bounds",
                (),
                "Local inequalities on every parent-child edge do not establish the search-tree invariant. "
                "Check strict inherited lower and upper bounds, or the entire in-order sequence. "
                "Start with a small tree with valid shape and path summaries. Change only a deeper key so that it crosses an ancestor bound while adjacent comparisons remain true. "
                "If subtree extrema are used, check maximum on the left and minimum on the right.",
                priority=6,
            ),
            Branch(
                "empty-children-and-path-state",
                (r"\b(?:color|colour|black|nil|nullptr|black_?height)\b",),
                "Distinguish a real node with no children from its two implicit leaf children. "
                "Apply the same path-score base case to either absent child and count each real node exactly once. "
                "For colored trees check the empty tree, a real red leaf with a black parent, and mirror shapes with exactly one absent child. "
                "Keep the search-tree ordering correct to isolate color and path-score errors.",
                priority=6,
            ),
        ),
    ),
    Branch(
        "event sweep",
        (r"\b(?:\w*event\w*|z1|z2|\w*endpoint\w*)\b", r"\b(?:sort|sorted|sweep)\b"),
        children=(
            Branch(
                "objective-and-reconstruction",
                (),
                "A feasible state can have a worse objective than a later feasible state. Compare small states with different objective values. "
                "For early exit on feasibility, place the worse feasible state first in the order the program actually visits. "
                "For endpoint sweeps apply all events at one coordinate before inspecting the next interval of positive width. "
                "Make sure reconstruction covers the same expanded event list as value computation. Each interval can contribute two events. "
                "Validate the output set independently. Where disjoint footprints are guaranteed, an exact cell-coverage oracle can check tiny instances.",
                priority=6,
            ),
        ),
    ),
    Branch(
        "bitwise interval score",
        (r"\^|\bxor\w*\b", r"\b(?:max|maximum|max_element)\s*\(", r"\b(?:for|while)\b"),
        children=(
            Branch(
                "independent-interval-oracle",
                (),
                "If all terms are masked by the same interval maximum, bitwise AND distributes over their XOR. "
                "Enumerate legal intervals on a small array with a direct running XOR and running maximum. "
                "Check inclusive endpoints and minimum length. If candidate pruning keeps a few endpoints per class, "
                "derive which pairs it can represent and show a missing necessary pair before reporting an error.",
                priority=5,
            ),
            Branch(
                "fixed-window-length",
                (
                    r"\b(?:min|range)\s*\([^\n]*\+\s*\d{2,}|\b\w+\s*<=?\s*\w+\s*\+\s*\d{2,}",
                ),
                "Calculate the last interval length visited by the bounded loop, including its endpoint convention. "
                "If longer intervals are legal, use the first omitted length when both implementations can finish cheaply. "
                "Use neutral filler and draw the exact score with and without the far endpoint. Confirm that every shorter legal interval has a lower score.",
                priority=6,
            ),
        ),
    ),
    Branch(
        "greatest common divisor",
        (GCD_SIGNAL,),
        context=GCD_CONTEXT,
        children=(
            Branch(
                "small-grid-and-symmetry",
                (),
                GCD_GRID
                + " For scalar GCD the answer is symmetric under swapping the arguments.",
            ),
            Branch(
                "euclidean-transition",
                (r"\b(?:while|return)\b|%|-=|\b(?:swap|std::gcd)\b",),
                "Trace the old operands through (a,b) to (b,a%b), or the equivalent subtraction "
                "step. Check that the state shrinks, stop before a zero divisor, and trace which "
                "operand is returned. Try a case with more than one nonzero remainder.",
            ),
            Branch(
                "divisibility-shortcut",
                (r"\b(?:if|else|switch)\b",),
                "Check that the reported value divides both operands and is the greatest such "
                "divisor. For a shortcut that assumes sorted operands, run the reverse order and "
                "trace equal operands and exact multiples.",
            ),
        ),
    ),
    Branch(
        "divisor arithmetic",
        (DIVISOR_SIGNAL,),
        context=DIVISOR_CONTEXT,
        children=(Branch("upper-bound-prime-and-square", (), DIVISOR_BOUNDARIES),),
    ),
    Branch(
        "periodic intervals",
        (r"\b(?:\w*hour\w*|\w*minut\w*|\w*interval\w*|\w*period\w*)\b|\*\s*60\b",),
        children=(
            Branch(
                "event-conservation",
                (r"\b(?:append|push_back|emplace_back)\s*\(", r"[+-]1\b"),
                "For an event sweep, derive the sign of each endpoint from a single interval on each side of the period boundary. "
                "Tabulate the state on both sides of every endpoint. Each participant contributes one on its active pieces and zero elsewhere. "
                "Then combine a wrapped and a straight interval. A reversed event can make an active-count equality accidentally pass when one participant is missing.",
                priority=5,
            ),
            Branch(
                "intersection-shape",
                (r"\bintersect\w*\s*\(", r"\[\s*0\s*\]"),
                "Write the type and shape of the accumulator before the first intersection and after its result is assigned. "
                "If a list of interval pairs becomes one bare pair, a later indexing operation changes meaning from first interval to first endpoint. "
                "Trace the second update separately from the first. Check the helper domain and the union of pieces it is supposed to represent.",
                priority=5,
            ),
            Branch(
                "endpoint-components",
                (
                    r"\b(?:if|elif|while)\b[^;\n]*\*\s*\d+\s*\+\s*(\w+)\s*[<>]=?[^;\n]*\*\s*\d+\s*\+\s*\1\b",
                ),
                "Compare the two operands of the wrap guard with the actual endpoints inserted into the event list. "
                "If the same low-order field occurs on both sides, it cancels. Set the high-order fields equal and choose distinct low-order fields with start greater than end. "
                "The true guard must detect wrap while a guard comparing only the high-order fields does not. For one participant, compute the exact open duration and trace the inserted events through to stdout.",
                priority=5,
            ),
            Branch(
                "period-split",
                (r"\b(?:if|else)\b",),
                "For start>end with period P, the active pieces are [0,end) and [start,P) under half-open semantics. "
                "Check the exact endpoint attached to each opening and closing event. Reversing the endpoints inside the pieces fills the excluded gap and may give a participant two contributions. "
                "Place an ordinary interval strictly inside that gap and compare the sweep with a direct per-position conjunction. Check equal endpoints using the task's full-period or empty convention.",
            ),
            Branch(
                "intersection-of-unions",
                (r"\b(?:for|while)\b", r"\b(?:intersect\w*|overlap\w*|min|max)\s*\("),
                "With one ordinary interval O and two wrapped participants A and B, the intended set is O ∩ (A_low ∪ A_high) ∩ (B_low ∪ B_high). "
                "Even without O, intersect every compatible pair of pieces. Intersecting only lower with lower and upper with upper can lose a mixed overlap. "
                "If nested loops intersect O with one wrapped piece at a time and add lengths, isolate a segment where just one wrapped participant is active, or where the same segment gets added twice. "
                "Split at sorted endpoints and count a segment only when every participant is active. Evaluate the actual additions on the very same input.",
                priority=2,
            ),
        ),
    ),
    Branch(
        "prefix comparisons",
        (r"\b(?:\w*prefix\w*|pref\w*|\w*lcp\w*|\w*substr\w*|starts_?with|compare)\b",),
        children=(
            Branch(
                "cyclic-competition",
                (r"%\s*(?:n|size|count)\b|\b(?:slice_?max|range_?max)\s*\(",),
                "When entering text selects the first match along a cycle, list the actual competitors in scan order. "
                "Compare separately the origin, the destination, and the entries after wrapping. The required prefix is one character longer than the maximum exact common prefix among earlier competitors. "
                "Check whether the destination is long enough, then replay the selection. Compare a wrapped and an unwrapped interval to catch off-by-one and endpoint swaps.",
                priority=5,
            ),
            Branch(
                "reused-prefix",
                (
                    r"\b(?:max|lcp\w*|\w*substr\w*)\s*\([^;\n]*\b(?:best\w*|max\w*|mx|offset\w*|start\w*|pref\w*)\b",
                ),
                "If a running best k from one pair is passed as the starting index of a new comparison, the new pair must already agree on [0,k). "
                "Pick a target, a prior competitor with exact LCP k>0, then a competitor long enough to agree at position k but disagree earlier. Arrange them in the actual traversal order. "
                "Trace the real LCP from position zero, the candidate's computed LCP, and how the inflated value changes the chosen action or its minimum cost.",
                priority=4,
            ),
            Branch(
                "length-and-index",
                (r"(?:len\s*\(|\.size\s*\(|\.length\s*\(|substr|\[)",),
                "Try equal strings, a proper prefix and a mismatch at the last shared position. Trace inclusive positions versus prefix lengths and preserve shorter valid choices.",
            ),
            Branch(
                "exact-equality",
                (r"\b\w*hash\w*\b[^;\n]*(?:==|!=|%)|(?:==|!=)[^;\n]*\b\w*hash\w*\b",),
                "Check whether matching hashes are followed by exact comparison. For a rolling hash with a small modulus, enumerate short legal strings of the same length using the source recurrence. "
                "Find equal hashes for two strings whose first characters differ. Appending the same suffix preserves the collision and can place it at the first length queried by binary search. "
                "Trace every midpoint against direct string comparison and make the wrong prefix change the cheapest legal action or the final answer.",
                priority=6,
            ),
            Branch(
                "stop-condition",
                (r"\b(?:break|continue)\b",),
                "Inside a competitor scan, distinguish a fixed target that is too short from the current competitor being too short. "
                "A competitor shorter than pref cannot match pref, but a later, longer competitor may still affect the result. "
                "Place a short competitor between longer contenders and trace the actual scan, including the transition lost at break. Recompute the cheapest legal action with a direct prefix scan.",
                priority=4,
            ),
            Branch(
                "action-replay",
                (r"\b(?:graph|dijkstra|dist\w*|push_back)\b",),
                "If transitions represent user actions, replay each action with the current state and exact matching rules. Verify destination, cost and that the next query starts at the previous destination. "
                "A skipped reset is harmless when the search root and graph are unchanged. If a shortcut edge is missing, compare its cost with the preserved sequence of unit moves before claiming a change to the optimum.",
                priority=3,
            ),
        ),
    ),
    Branch(
        "traversal",
        (r"\b(?:bfs|dfs|\w*queue|deque|heappop|popleft)\b",),
        children=(
            Branch(
                "edge-membership",
                (
                    r"\[[^\]\n]+\]\s*(?:\+\s*1\s*\+\s*\w+\[[^\]\n]+\]\s*==|==\s*\w+\[[^\]\n]+\]\s*-\s*1\b)",
                ),
                "For each original undirected unit edge (u,v), compare candidate membership to dS[u]+1+dT[v]=dS[T] or the opposite orientation. "
                "Only one orientation can satisfy this equality. Scanning both stored arcs is valid when only matching orientations contribute. Collapsing parallel input records loses multiplicity. "
                "Reverse the endpoints or relabel vertices and expect the same count. A parallel copy keeps distances unchanged and should receive the same membership as the original edge. "
                "Check reverse traversal against the union of edge IDs, independent of how many times the queue reaches a vertex.",
                context=r"(?:р[её]б\w*[^.\n]{0,90}кратчайш\w*|edges?[^.\n]{0,90}shortest path)",
                priority=5,
            ),
            Branch(
                "shared-state",
                (
                    (
                        r"\b(?:\w*dist\w*|\w*edge\w*|\w*prev\w*|\w*count\w*)\b|"
                        r"\b\w+\s*(?:\+=|-=)\s*\w+\["
                    ),
                ),
                "In a reverse traversal over shortest-path predecessors, trace two branches that reach the same predecessor and then share a downstream step of the reverse walk. "
                "If the update is answer-- or answer-=edge_count, write a visit count for each edge. A shared edge contributes once to the union even if two routes reach it. "
                "Compare with counting each original edge independently using distances from both ends. Setting a boolean flag twice changes work but leaves the count unchanged.",
                priority=4,
            ),
            Branch(
                "identity",
                (r"\b(?:graph|edges|adj|adjacency|\w*visited\w*)\b",),
                "Check that each edge retains its identity and the intended direction. Include parallel edges only if allowed. Compare counts of edge records with counts of endpoint pairs.",
            ),
            Branch(
                "work-per-visit",
                (r"\b(?:for|while)\b", r"\b(?:pop\w*|dequeue)\s*\("),
                "If each queue pop scans every stored arc, multiply the number of popped states by the arc count, including both orientations and each full traversal. "
                "If predecessors are enqueued repeatedly, count queue entries per vertex by summing contributions from each incoming predecessor arc. Parallel edge records multiply those contributions. "
                "Check whether extra visits change the aggregate or just the work. Report the resulting work bound from source.",
                static=True,
                priority=4,
            ),
        ),
    ),
    Branch(
        "partition and allocation",
        (r"\b(?:sort|sorted|min|max|heap\w*|\w*group\w*|\w*best\w*|\w*price\w*)\b",),
        children=(
            Branch(
                "local-versus-global",
                (r"\b(?:min|max|choice|best|\w*sum\w*|\w*cost\w*|\w*total\w*)\b",),
                "For a greedy ratio choice or tie, compare two offers with the same exact ratio by cross multiplication. Include an input where committing to one changes the remaining requirement and the cost of finishing. "
                "Trace both choices through completion and compare total cost with a small exhaustive enumeration or a DP whose state saturates at the target. A local ratio tie matters only if total cost differs.",
            ),
            Branch(
                "ordering-and-ties",
                (r"\b(?:sort|sorted|priority_queue|heap\w*)\b",),
                "Derive the comparison by swapping two adjacent choices in the objective. Test tied keys with distinct secondary costs and verify that input identities survive reordering.",
            ),
            Branch(
                "rounding-groups",
                (r"(?:\b(?:ceil|floor|divmod)\s*\(|//|%)",),
                "Trace integer group counts immediately below, at and above a legal threshold. Check that combining groups preserves leftovers, their charges and the total count.",
            ),
            Branch(
                "same-objective",
                (
                    r"\bif\b[^;\n]*(?:<=|>=|<|>)\s*\(?\s*\b(?:\w*best\w*|\w*optimum\w*|answer|ans|incumbent)\b",
                    r"\b(?:\w*best\w*|\w*optimum\w*|answer|ans|incumbent)\b\s*=[^;\n]*\+",
                ),
                "Trace each incumbent update. If the guard tests extra < best but the assignment stores spent+extra, derive a state with spent>0 and extra<best<spent+extra. "
                "The guard passes while the stored minimum increases. Pick a small input that actually reaches such a state and record the incumbent before and after the assignment. "
                "Verify that no later update repairs the final output by an exact small optimization oracle.",
                priority=4,
            ),
        ),
    ),
    Branch(
        "pairwise allocations",
        (r"\b(?:\w*score\w*|points?|\w*quota\w*|\w*residual\w*|teams?|wins?|table)\b",),
        context=TOURNAMENT_CONTEXT,
        children=(
            Branch(
                "live-opponent-order",
                (
                    r"\b(?:sort|min(?:_element)?|max(?:_element)?)\s*\(",
                    r"\[[^\]\n]+\]\s*\[",
                ),
                "Separate original target totals, points already accumulated, and remaining demands. "
                "Trace the ordering key for both the selected row and its remaining peers after the first debit. Initial ties can split and reverse. "
                "Find a feasible small table where the next peer has less demand than the chosen credit or the selected row needs the maximum legal credit in its last cell. "
                "Check the final row sums and paired conservation instead of comparing two valid tables byte by byte.",
                priority=5,
            ),
            Branch(
                "constant-match-total",
                (r"\b(?:wins?|draws?)\b",),
                "When each pair plays once with scores 2k,k,0, every pair contributes 2k and the exact total is 2k*n*(n-1)/2. "
                "Check zero diagonal, allowed cell values, paired sum and each requested row total. "
                "The m smallest row totals must sum to at least 2k*m*(m-1)/2, since their internal matches alone contribute that much. "
                "Generate feasible tiny inputs by taking row sums of actual small tables.",
                context=TOURNAMENT_CONTEXT,
                priority=3,
            ),
            Branch(
                "residual-feasibility",
                (r"\b(?:sort|min|max|for|while)\b", r"\[[^\]\n]+\]\s*\["),
                "With paired cells satisfying x_ij+x_ji=K, maintain remaining quotas r_i and the number of unfilled cells d_i for both endpoints. "
                "After using x against i and K-x against j, both new residuals must lie in [0,K*d_i'] and [0,K*d_j']. "
                "Look for tied initial totals that acquire different residuals. Generate small valid totals from a complete legal matrix, then exactly enumerate completions after the greedy move. "
                "Verify diagonal, paired sums and each target row total. Several different matrices can be valid.",
                priority=4,
            ),
            Branch(
                "nonnegative-quota",
                (
                    r"--\s*\w|\w--|\[[^\]\n]+\]\s*-=",
                    r"\[[^\]\n]+\]\s*\[",
                    r"\b(?:unsigned|size_t|uint(?:8|16|32|64)_t)\b",
                ),
                "When the code checks one endpoint before debiting both, trace the earlier allocations until the other endpoint has zero remaining quota and the chosen transfer is positive. "
                "A zero size_t counter decremented in C++ becomes a large unsigned value, which can reorder later choices. "
                "Compare the final exact row sums with the requested totals on a small matrix with a known legal completion.",
                priority=5,
            ),
        ),
    ),
    Branch(
        "numeric expressions",
        (r"(?:[*/%]|\b(?:int|pow|sqrt|float|double)\b)",),
        children=(
            Branch(
                "decimal-parser-domain",
                (
                    r"\bint\s*\(\s*input\s*\(",
                    r"\b10\s*\*\*\s*\d{4,}\b|\bset_int_max_str_digits\b",
                ),
                "For int(input()), compare the permitted digits in one decimal token with the active CPython integer-string conversion limit. "
                "Check whether a configuration call executes before conversion, and contrast one long token with many short tokens. "
                "If parsing fails on a valid token, identify the exception and its line separately from any arithmetic or membership result.",
                suffixes=(".py",),
                priority=4,
            ),
            Branch(
                "guard-versus-formula",
                (r"\b(?:if|while)\b[^\n]*(?:\*|/|%)",),
                "Rewrite arithmetic used as a predicate in direct mathematical terms. Compare zero, equality and both sides of a legal boundary with exact integers or rationals.",
            ),
            Branch(
                "representation-limit",
                (
                    r"(?:\bint\s*\(|\bstr\s*\(|from_chars|stoi|stoll)",
                    r"(?:set_int_max_str_digits|\b10\s*\*\*|from_chars|stoi|stoll)",
                ),
                "Trace a whole decimal stdin token into int(token), and any integer printed by str or print in the opposite direction. "
                "Compare the largest permitted length of one token with CPython's configured decimal conversion limit (normally 4300). "
                "A list membership test against the original integers can be mathematically sound even if the parser cannot represent every allowed token. Report the conversion limit separately.",
                static=True,
                priority=4,
            ),
            Branch(
                "fixed-capacity",
                (
                    (
                        r"\b(?:int|long(?:\s+long)?|char|bool|short|size_t)\s+\w+\s*"
                        r"\[\s*(?:\d[\d' +*-]*|(?-i:[A-Z_][A-Z0-9_]*))\s*\]"
                    ),
                ),
                "Write down the declared length and the loop index interval for each individual array. For a zero-based loop with count records, it needs count slots; a one-based loop also needs the zero slot. "
                "Reconcile duplicated orientations or sentinels with the indexing. When two arrays hold fields of the same record, verify the capacity of each against the shared index. "
                "Explain any bound violation from source and constraints without executing undefined behavior.",
                static=True,
                priority=4,
            ),
            Branch(
                "repeated-work",
                (
                    r"\b(?:for|while)\b",
                    r"(?:\*\*|\b(?:pow|sum|count)\s*\(|\b(?:if|elif)\b[^\n]*\bin\s+\w+)",
                ),
                "Separate one-time preprocessing from per-query work. If the digit loop computes base**i afresh, account for each power and addition on growing integers. A rolling value x=base*x+digit gives a direct exact parse. "
                "For x in a list of L terms, a miss can take L comparisons. Derive the combined query count times per-query work, even when the arithmetic is exact.",
                static=True,
                timing=True,
            ),
            Branch(
                "divisor-scan",
                (r"\b(?:while|for)\b", r"(?:%=|%\s*\w+)"),
                "If a loop tries all d from 1 through min(a,b), use that exact inclusive count even when the gcd is discovered early. "
                "Substitute the joint upper corner of the allowed operands into min(a,b) for a source-level cost estimate. "
                "Check for an early break or an actual shrinking bound before claiming the full count. "
                "Compare it with remainder reduction. The scan can still return the correct largest divisor.",
                static=True,
                timing=True,
            ),
        ),
    ),
    Branch(
        "repeated queries",
        (r"\b(?:for|while)\b",),
        children=(
            Branch(
                "input-output-volume",
                (r"\bfor\b[^\n]*\brange\s*\(", r"\binput\s*\(", r"\bprint\s*\("),
                "If the candidate reads a separate record and prints a separate answer "
                "on every iteration, fill the byte budget with the shortest legal repeated "
                "row as the first test. Trace which row gives the longest answer and can "
                "satisfy all queries at the earliest step of the reference. Among equally "
                "good numeric rows choose the smallest. Include the count header and newlines "
                "in the byte budget.",
                static=True,
                priority=8,
                timing=True,
                suffixes=(".py",),
            ),
            Branch(
                "overlapping-scans",
                (
                    r"\b(?:\w*(?:slice|range)\w*(?:min|max)\w*|\w*(?:min|max)\w*(?:slice|range)\w*)\s*\(",
                ),
                "If every pair scans the interval between its endpoints and the complementary cyclic interval, the total scanned length per pair is the full collection. For one interval, sum the lengths across pairs. "
                "Account separately for exact prefix comparisons. Distinct maximum-length names can share a long prefix while differing only in a short fixed-width suffix. "
                "Check whether a running aggregate or precomputed range query gives the same value. Report this as cost when the direct range result is correct.",
                static=True,
                timing=True,
            ),
            Branch(
                "membership",
                (r"\bif\b[^\n]*\bin\s+\w+|\bfind\s*\(",),
                "Determine whether membership checks the original key and derive the lookup cost for the actual collection. Separate generated data size from the number of queries.",
                static=True,
                timing=True,
            ),
            Branch(
                "residue-bucket-scan",
                (
                    r"\[[^\]\n]*%[^\]\n]*\]\.append\(",
                    r"\b(?:if|elif)\b[^\n]*\bin\s+\w+\[[^\]\n]*%[^\]\n]*\]",
                ),
                "Reproduce the append order and find the longest residue bucket. Repeating "
                "its last legal key forces a full scan on every query. Also try the smallest "
                "nonmember with that residue. Count the query header and newlines in the byte "
                "budget, and rank by the number of queries times the bucket size. Separate "
                "this lookup cost from preprocessing and I/O. If bucket construction is fixed, "
                "its maximum size is independent of the query count.",
                static=True,
                priority=6,
                timing=True,
                suffixes=(".py",),
            ),
        ),
    ),
    Branch(
        "state transitions",
        (r"\b(?:dp|memo|state|\w*round\w*|\w*dist\w*|\w*gcd\w*)\b",),
        children=(
            Branch(
                "transition-and-final-state",
                (r"(?:\b(?:if|while|for)\b|\w+\s*=)",),
                "State what the value means before and after one transition. Trace a genuine improvement arriving late, an unchanged optimum and the final value consumed by the caller.",
            ),
        ),
    ),
)


def decision_routes(source, observations=(), *, statement="", suffix=""):
    lines = source.splitlines()
    attempted = {
        item.get("review_path")
        for item in observations
        if item.get("verdict") in {"match", "already_checked", "no_case"}
    }
    routes = []

    def visit(branch, path, inherited_lines):
        if branch.suffixes and suffix not in branch.suffixes:
            return
        signals = [
            [
                i
                for i, line in enumerate(lines, 1)
                if re.search(pattern, line, re.IGNORECASE)
            ]
            for pattern in branch.patterns
        ]
        if not all(signals) and not (
            branch.context and re.search(branch.context, statement, re.IGNORECASE)
        ):
            return
        path = (*path, branch.name)
        anchors = sorted({i for hits in signals for i in hits[:4]}) or inherited_lines
        if branch.question:
            routes.append(
                (
                    branch.priority,
                    {
                        "path": " / ".join(path),
                        "lines": anchors,
                        "check": branch.question,
                        "mode": "static" if branch.static else "functional",
                        **({"timing": True} if branch.timing else {}),
                    },
                )
            )
        for child in branch.children:
            visit(child, path, anchors)

    for branch in TREE:
        visit(branch, (), [])
    return [
        r
        for _, r in sorted(
            routes,
            key=lambda item: (
                item[1]["mode"] == "static",
                item[1]["path"] in attempted,
                -item[0],
            ),
        )
    ]


def visible_routes(routes, visible=None, *, functional_limit=6, static_limit=3):
    if visible is not None:
        routes = [
            route
            for route in routes
            if not route["lines"] or any(i in visible for i in route["lines"])
        ]
    return [r for r in routes if r["mode"] == "functional"][:functional_limit] + [
        r for r in routes if r["mode"] == "static"
    ][:static_limit]
