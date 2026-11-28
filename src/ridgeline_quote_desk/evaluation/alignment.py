"""Pair answer-key lines with pipeline output lines.

Line numbers shift when the extractor merges, splits, drops or invents a line (e.g. a
delivery note read as an item), so pairing by number alone would make one slip throw off every
later line. Both sides list items in document order, so they are paired with an order-preserving
sequence alignment (Needleman-Wunsch style DP) that maximizes the total `as_written` similarity.
A matching line number is only a tie-breaker, which matters for near-identical neighbours such
as two sizes of the same valve.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz

SAME_LINE_BONUS = 5.0
MIN_SIMILARITY = 60.0            # accept a pair on text alone
MIN_SIMILARITY_SAME_LINE = 30.0  # accept a weaker text match when the line numbers agree


def _norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def similarity(a: str | None, b: str | None) -> float:
    """0-100. partial_ratio handles outputs that append a description to the key's part number."""
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    return max(fuzz.token_set_ratio(a, b), fuzz.partial_ratio(a, b))


@dataclass
class Alignment:
    pairs: list[tuple[dict[str, Any], dict[str, Any], float]] = field(default_factory=list)  # (key, out, sim)
    missing: list[dict[str, Any]] = field(default_factory=list)   # key lines with no output line
    spurious: list[dict[str, Any]] = field(default_factory=list)  # output lines with no key line

    @property
    def renumbered(self) -> int:
        return sum(k["line"] != o.get("line") for k, o, _ in self.pairs)


def align(key_lines: list[dict[str, Any]], out_lines: list[dict[str, Any]]) -> Alignment:
    n, m = len(key_lines), len(out_lines)
    score = [[None] * m for _ in range(n)]  # pair score, None when the pair is not allowed
    sims = [[0.0] * m for _ in range(n)]
    for i, k in enumerate(key_lines):
        for j, o in enumerate(out_lines):
            sim = similarity(k.get("as_written"), o.get("as_written"))
            same_line = k.get("line") == o.get("line")
            sims[i][j] = sim
            if sim >= MIN_SIMILARITY or (same_line and sim >= MIN_SIMILARITY_SAME_LINE):
                score[i][j] = sim + (SAME_LINE_BONUS if same_line else 0.0)

    # best[i][j] = best total score aligning key_lines[i:] with out_lines[j:]; gaps cost nothing.
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            options = [best[i + 1][j], best[i][j + 1]]
            if score[i][j] is not None:
                options.append(score[i][j] + best[i + 1][j + 1])
            best[i][j] = max(options)

    result = Alignment()
    used_k: set[int] = set()
    used_o: set[int] = set()
    i = j = 0
    while i < n and j < m:
        if score[i][j] is not None and best[i][j] == score[i][j] + best[i + 1][j + 1]:
            result.pairs.append((key_lines[i], out_lines[j], round(sims[i][j], 1)))
            used_k.add(i)
            used_o.add(j)
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    result.missing = [k for i, k in enumerate(key_lines) if i not in used_k]
    result.spurious = [o for j, o in enumerate(out_lines) if j not in used_o]
    return result
