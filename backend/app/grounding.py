"""Numerical grounding of the final answer (D36). Pure and deterministic: no LLM judge, no I/O.

Every number and every rank claim in the answer text must be derivable from the evidence the answer cites:
- numbers: cell values (at any display rounding, with %, k/M/B scaling), coverage days and percentages,
  shares, category totals, descriptive series statistics, ranks, counts of hubs / rows / exclusions,
  filter thresholds, numbers in column labels, exclusion reasons and the cited limitation texts, numbers
  in the user's question, and calendar years (1900-2100). ISO dates and evidence ids are ignored.
- rank claims ("3rd of 8", "#2", "ranked 4", "second-highest"): the rank (and the "of" total) must exist
  in the evidence: ranking rows (rank of `ranked_count`), analyze_hub `index_rank` / `hazard_ranks`, or a
  comparison's `highest` (rank 1). When the sentence names hubs, the rank must belong to one of them.
A claim that fails is returned with its text so the validator can ask the model for a correction.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from app import metrics
from app.contracts import (
    Cell,
    ComparisonContext,
    HubBreakdownContext,
    Matrix,
    RankingContext,
    TimeSeriesContext,
)

# Same tokenisation as the product evaluation (backend/evals/goldens.py): a number is a maximal run of digits
# (thousands commas, decimals) not glued to a letter, digit, '.' or ',' on its left ('E7', 'v1.20': none).
NUMBER_RE = re.compile(r"(?<![\w.,])-?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\d])(?!\.\d)(?!,\d{3})")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{4}-\d{2}\b(?!-)")
SCALE_RE = re.compile(r"\s*(billion|bn|million|thousand|[BMK])\b", re.IGNORECASE)
SCALES = {"billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
ORDINAL_WORDS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
}
_WORD = "|".join(ORDINAL_WORDS)
PAIR_RE = re.compile(
    r"(?<![\w.,])#?\s?(\d+)(?:st|nd|rd|th)?\s+(?:of|out of)\s+(?:the\s+|all\s+)?(\d+)\b", re.I
)
RANK_RE = re.compile(
    r"(?<![\w.,])#\s?(\d+)\b|(?<![\w.,])(\d+)(?:st|nd|rd|th)\b|\brank(?:ed|s|ing)?\s+(?:#\s?)?(\d+)\b", re.I
)
WORD_RANK_RE = re.compile(
    rf"\b({_WORD})[- ](?:highest|lowest|largest|smallest|most|least|greatest|place|ranked|position)\b"
    rf"|\brank(?:ed|s)?\s+(?:in\s+)?({_WORD})\b",
    re.IGNORECASE,
)
SENTENCE_RE = re.compile(r"(?:[^.!?\n]|\.(?=\d))+(?:[.!?]+|$)")
ENUMERATION_RE = re.compile(r"(?m)^\s*(?:#{1,6}\s*)?(?:[-*]\s*)?\d+[.)]\s")


@dataclass
class Allowed:
    values: set[float] = field(default_factory=set)
    ranks: dict[str, set[tuple[int, int | None]]] = field(default_factory=dict)  # hub_id -> (rank, of)
    hub_names: dict[str, list[str]] = field(default_factory=dict)  # hub_id -> lowercase names

    def add(self, *values: float | None) -> None:
        for v in values:
            if v is not None:
                self.values.add(float(v))
                self.values.add(abs(float(v)))

    def add_rank(self, hub_id: str, rank: int | None, of: int | None) -> None:
        if rank is not None:
            self.ranks.setdefault(hub_id, set()).add((rank, of))
            self.add(rank, of)


def _numbers_in(text: str) -> list[float]:
    return [float(m.group(1).replace(",", "") + (m.group(2) or "")) for m in NUMBER_RE.finditer(text)]


def _add_cell(allowed: Allowed, cell: Cell) -> None:
    allowed.add(cell.value)
    if cell.coverage is not None:
        cov = cell.coverage
        allowed.add(cov.valid_days, cov.expected_days, cov.expected_days - cov.valid_days)
        if cov.expected_days:
            allowed.add(cov.valid_days / cov.expected_days * 100)


def allowed_from(
    matrices: Sequence[Matrix], extra_text: Iterable[str] = (), extra_values: Iterable[float] = ()
) -> Allowed:
    allowed = Allowed()
    allowed.add(0, *extra_values)
    for text in extra_text:
        allowed.add(*_numbers_in(DATE_RE.sub(" ", text)))
    for m in matrices:
        for snap in m.hub_snapshots:
            names = {snap.name.lower(), snap.name.split(",")[0].lower(), snap.hub_id.replace("_", " ")}
            allowed.hub_names.setdefault(snap.hub_id, sorted(names))
        hubs = {r.hub_id for r in m.rows}
        allowed.add(len(m.rows), len(hubs), len(m.excluded), len(hubs) + len(m.excluded), len(m.columns))
        for column in m.columns:
            allowed.add(*_numbers_in(DATE_RE.sub(" ", f"{column.label} {column.unit}")))
            if column.period is not None:
                allowed.add((column.period.end - column.period.start).days + 1)
        for row in m.rows:
            for cell in row.cells.values():
                _add_cell(allowed, cell)
            if row.rank is not None:
                of = m.context.ranked_count if isinstance(m.context, RankingContext) else None
                allowed.add_rank(row.hub_id, row.rank, of or len(m.rows))
        for exclusion in m.excluded:
            for cell in exclusion.cells.values():
                _add_cell(allowed, cell)
            allowed.add(*_numbers_in(DATE_RE.sub(" ", exclusion.reason)))
        for code in m.limitation_codes:
            allowed.add(*_numbers_in(metrics.LIMITATION_TEXT[code]))
        ctx = m.context
        if isinstance(ctx, RankingContext | ComparisonContext | TimeSeriesContext):
            for flt in ctx.filters:
                allowed.add(flt.value)
        if isinstance(ctx, RankingContext):
            allowed.add(ctx.limit, ctx.ranked_count)
            for d in ctx.dominant.values():
                allowed.add(d.share * 100, d.share)
        if isinstance(ctx, ComparisonContext):
            for key, leaders in ctx.highest.items():
                comparable = [r for r in m.rows if r.cells[key].value is not None]
                comparable = [r for r in comparable if r.hub_id not in ctx.not_comparable.get(key, [])]
                for hub_id in leaders:
                    allowed.add_rank(hub_id, 1, len(comparable))
            for per_hub in ctx.dominant.values():
                for d in per_hub.values():
                    allowed.add(d.share * 100, d.share)
        if isinstance(ctx, HubBreakdownContext):
            if ctx.index is not None:
                _add_cell(allowed, ctx.index)
            if ctx.index_rank is not None:
                allowed.add_rank(ctx.hub_id, ctx.index_rank.rank, ctx.index_rank.of)
            for r in ctx.hazard_ranks.values():
                allowed.add_rank(ctx.hub_id, r.rank, r.of)
            if ctx.dominant is not None:
                allowed.add(ctx.dominant.share * 100, ctx.dominant.share)
            for share in ctx.shares.values():
                allowed.add(share * 100, share)
            for cell in ctx.category_totals.values():
                _add_cell(allowed, cell)
            allowed.add(len(ctx.peer_hub_ids))
        if isinstance(ctx, TimeSeriesContext):
            allowed.add(len(ctx.period_labels))
            for st in ctx.period_stats:
                allowed.add(st.first, st.last, st.change, st.min, st.max, st.periods_with_value)
    return allowed


def _matches(token: float, decimals: int, scale: float, allowed: Allowed) -> bool:
    shown = token * scale
    tolerance = 0.5 * 10 ** (-decimals) * scale
    return any(abs(v - shown) <= tolerance + 1e-9 * max(abs(v), 1.0) for v in allowed.values)


def _hubs_in(sentence: str, allowed: Allowed) -> list[str]:
    low = sentence.lower()
    return [h for h, names in allowed.hub_names.items() if any(n and n in low for n in names)]


def _rank_ok(rank: int, of: int | None, hubs: list[str], allowed: Allowed) -> bool:
    pools = [allowed.ranks.get(h, set()) for h in hubs] if hubs else list(allowed.ranks.values())
    pairs = set().union(*pools) if pools else set()
    if of is None:
        return any(r == rank for r, _ in pairs)
    return (rank, of) in pairs


def unsupported_claims(text: str, allowed: Allowed) -> list[str]:
    """Number and rank claims in `text` that the evidence does not support (empty list = grounded)."""
    problems: list[str] = []
    text = ENUMERATION_RE.sub(" ", text)  # "1. Hurricane", "### 2. Flood": list numbering, not claims
    for match in SENTENCE_RE.finditer(text):
        sentence = match.group(0)
        clean = DATE_RE.sub(lambda m: " " * len(m.group(0)), sentence)
        hubs = _hubs_in(clean, allowed)
        consumed: list[tuple[int, int]] = []
        for m in PAIR_RE.finditer(clean):
            rank, of = int(m.group(1)), int(m.group(2))
            is_rank = _rank_ok(rank, of, hubs, allowed)
            is_count = (
                _matches(rank, 0, 1, allowed)
                and _matches(of, 0, 1, allowed)
                and not re.search(r"\d(?:st|nd|rd|th)|#", m.group(0))
            )
            if not (is_rank or is_count):
                problems.append(m.group(0).strip())
            consumed.append(m.span())
        for m in RANK_RE.finditer(clean):
            if any(a <= m.start() < b for a, b in consumed):
                continue
            rank = int(next(g for g in m.groups() if g))
            if 1900 <= rank <= 2100 and "#" not in m.group(0):  # "the 2020s", years
                continue
            if not _rank_ok(rank, None, hubs, allowed):
                problems.append(m.group(0).strip())
            consumed.append(m.span())
        for m in WORD_RANK_RE.finditer(clean):
            word = (m.group(1) or m.group(2)).lower()
            if word == "first":
                continue  # "first" is too common in plain prose to police
            if not _rank_ok(ORDINAL_WORDS[word], None, hubs, allowed):
                problems.append(m.group(0).strip())
        for m in NUMBER_RE.finditer(clean):
            if any(a <= m.start() < b for a, b in consumed):
                continue
            digits, frac = m.group(1).replace(",", ""), m.group(2) or ""
            token = float(digits + frac)
            decimals = len(frac) - 1 if frac else 0
            if not frac and 1900 <= token <= 2100:  # calendar years
                continue
            scale_match = SCALE_RE.match(clean, m.end())
            scale = SCALES[scale_match.group(1).lower()] if scale_match else 1.0
            if not (_matches(token, decimals, scale, allowed) or _matches(token, decimals, 1.0, allowed)):
                problems.append(m.group(0) + (scale_match.group(0) if scale_match else ""))
    return list(dict.fromkeys(problems))
