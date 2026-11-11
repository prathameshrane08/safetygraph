"""Tokenising, light stemming and BM25 ranking (no external dependencies)."""

from __future__ import annotations

import math
import re
from collections import Counter

STOP = set(
    """a an and are as at be been being but by can could did do does for from had has have having he her his i if in
    into is it its may might more most must no nor not of on or our shall should so such than that the their them then
    there these they this those to too under until up very was we were what when where which while who whom why will
    with within would you your any all each other per via also only own same both few over out about after before
    between during above below again further once here how""".split()
)

_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)*")


def stem(word: str) -> str:
    """Very light suffix stripping, enough to match 'charging'/'charged'/'charges'."""
    w = word
    if len(w) <= 4 or w[0].isdigit():
        return w
    for suffix, repl in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""), ("ly", "")):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            w = w[: len(w) - len(suffix)] + repl
            break
    if len(w) > 4 and w[-1] == w[-2] and w[-1] not in "aeiouls":  # 'shutt' -> 'shut'
        w = w[:-1]
    return w


def tokens(text: str) -> list[str]:
    return [stem(t) for t in _WORD.findall(text.lower()) if t not in STOP and len(t) > 1]


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.4, b: float = 0.75):
        self.docs = docs
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = [len(d) for d in docs]
        self.avg = (sum(self.len) / len(docs)) if docs else 0.0
        df: Counter = Counter()
        for d in docs:
            df.update(set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        q = [t for t in dict.fromkeys(query) if t in self.idf]
        for tf, ln in zip(self.tf, self.len):
            s = 0.0
            for t in q:
                f = tf.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * ln / (self.avg or 1)))
            out.append(s)
        return out

    def top(self, query: list[str], k: int = 5, min_score: float = 0.0) -> list[tuple[int, float]]:
        scored = [(i, s) for i, s in enumerate(self.scores(query)) if s > min_score]
        scored.sort(key=lambda x: (-x[1], x[0]))
        return scored[:k]
