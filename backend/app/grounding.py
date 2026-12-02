"""Numerical grounding of the final answer (D36). Pure and deterministic: no LLM judge, no I/O.

Every number and every rank claim in the answer text must be derivable from the evidence the answer cites:
- numbers: cell values (at any display rounding, with %, k/M/B scaling), coverage days and percentages,
  shares, category totals, descriptive series statistics, ranks, counts of hubs / rows / exclusions,
  filter thresholds, numbers in column labels, exclusion reasons and the cited limitation texts, numbers
  in the user's question, and calendar years (1900-2100). ISO dates and evidence ids are ignored, and so is
  the day of the month inside a date written in words ("January 1, 1940", "1 Jan – 1 Dec 2026", "the 1st of
  January"; M8e): a date is not a quantitative claim. Counts next to a month name stay checked.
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
# Periods that do not end a sentence (M4b fix: "St. Louis" was split into "... St." + " Louis ...", so a true
# rank claim about St. Louis was checked against the wrong hub). Masked with a same-length placeholder before
# splitting, so spans stay aligned; hub names containing a period (e.g. a hub added as "Ft. Worth") too.
ABBREVIATION_RE = re.compile(
    r"\b(?:St|Ste|Ft|Mt|Pt|Mr|Mrs|Ms|Dr|Jr|Sr|Inc|Co|Corp|Ltd|No|approx|vs|cf|e\.g|i\.e)\.|\b(?:[A-Z]\.){2,}"
    r"|\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.(?=\s*\d)",  # [M8e] "Jan. 1, 1940"
    re.IGNORECASE,
)
_DOT = "\u2024"  # ONE DOT LEADER: never matched by the sentence, number or date patterns
# [M8e] Calendar dates written in words. Only the day-of-month token inside the date is exempt from the
# number check ("January 1, 1940", "Dec 31, 2025", "1 Jan - 1 Dec 2026" with any dash, "1st of January",
# "January 1-15"); years are exempt anyway. Month names are matched case-sensitively (capitalised, as in
# prose; lowercase "may" is a verb). Without a year, the date must be followed by punctuation, the end of the
# text, a dash or a range word, so a count next to a month name ("January 12 snow days", "12 January storms")
# is still checked; an ordinal right after a month ("January 12th") is always a date. Rank pairs ("1st of 8")
# never contain a month.
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?"
    r"|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b\.?"
)
_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?!\d)(?:st|nd|rd|th)?\b"
_DASH = r"\s*[-\u2010-\u2015]\s*"
_DATE_END = (
    r"(?:,?\s+(?:1[89]|2[01])\d{2}\b"  # a year follows: a date whatever comes next
    r"|(?=\s*(?:$|[,.;:!?)\]\-\u2010-\u2015]|(?:to|through|thru|until|till|and|or|onwards?)\b)))"
)
_ORDINAL_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)\b"
DAY_IN_DATE_RE = re.compile(
    rf"\b{_MONTH}\s+(?P<a1>{_DAY})(?:{_DASH}(?P<a2>{_DAY}))?{_DATE_END}"
    rf"|(?<![\w.,])(?P<b1>{_DAY})(?:{_DASH}(?P<b2>{_DAY}))?\s+(?:of\s+)?{_MONTH}{_DATE_END}"
    rf"|\b{_MONTH}\s+(?P<c1>{_ORDINAL_DAY})"  # "January 12th was cold": an ordinal after a month is a date
)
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
            for rng in (column.period, column.requested_period):  # D51: "1 Jan – 1 Dec 2026" in prose
                if rng is not None:
                    allowed.add(rng.start.day, rng.end.day, rng.start.year, rng.end.year)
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


def mask_calendar_days(text: str) -> str:
    """[M8e] Blank the day-of-month tokens of dates written in words (same length, so spans stay aligned)."""
    chars = list(text)
    for m in DAY_IN_DATE_RE.finditer(text):
        for group in ("a1", "a2", "b1", "b2", "c1"):
            if m.group(group):
                start, end = m.span(group)
                chars[start:end] = " " * (end - start)
    return "".join(chars)


def sentences(text: str, allowed: Allowed | None = None) -> list[str]:
    """Split into sentences without breaking at abbreviations ("St.", "U.S.", "e.g.", "vs.") or inside hub
    names that contain a period."""
    masked = ABBREVIATION_RE.sub(lambda m: m.group(0).replace(".", _DOT), text)
    names = sorted(
        {n for ns in (allowed.hub_names.values() if allowed else []) for n in ns if "." in n},
        key=len,
        reverse=True,
    )
    for name in names:
        masked = re.sub(
            re.escape(name).replace("\\.", "[.\u2024]"),
            lambda m: m.group(0).replace(".", _DOT),
            masked,
            flags=re.IGNORECASE,
        )
    return [m.group(0).replace(_DOT, ".") for m in SENTENCE_RE.finditer(masked)]


def unsupported_claims(text: str, allowed: Allowed) -> list[str]:
    """Number and rank claims in `text` that the evidence does not support (empty list = grounded)."""
    problems: list[str] = []
    text = ENUMERATION_RE.sub(" ", text)  # "1. Hurricane", "### 2. Flood": list numbering, not claims
    for sentence in sentences(text, allowed):
        clean = mask_calendar_days(DATE_RE.sub(lambda m: " " * len(m.group(0)), sentence))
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


def claim_hints(text: str, claims: list[str], allowed: Allowed, limit: int = 6) -> list[str]:
    """[M4b] What the evidence does support, per rejected claim, so one corrective retry is enough (the output
    gets a single repair): the ranks of the hubs named in the claim's sentence, or the closest values."""
    hints: list[str] = []
    split = sentences(ENUMERATION_RE.sub(" ", text), allowed)
    for claim in claims[:limit]:
        if PAIR_RE.search(claim) or RANK_RE.search(claim) or WORD_RANK_RE.search(claim):
            sentence = next((x for x in split if claim in x), "")
            hubs = _hubs_in(DATE_RE.sub(" ", sentence), allowed) or sorted(allowed.ranks)
            ranks = [
                f"{h} "
                + ", ".join(f"{r} of {o}" if o else str(r) for r, o in sorted(allowed.ranks.get(h, set())))
                for h in hubs
                if allowed.ranks.get(h)
            ]
            hints.append(f"'{claim}': ranks in the evidence: {'; '.join(ranks) or 'none'}")
            continue
        numbers = _numbers_in(claim)
        if not numbers:
            continue
        token = numbers[0]
        closest = sorted(allowed.values, key=lambda v: abs(v - token) / max(abs(token), 1e-9))[:3]
        shown = ", ".join(f"{v:.6g}" for v in closest)
        hints.append(f"'{claim}': closest values in the evidence: {shown}")
    return hints


# =========================================================================== wording (M4b: QA-10, QA-12)
# Deterministic checks of the user-facing text next to the numerical grounding above. Kept narrow so that
# ordinary prose passes: hub *names* ("Denver", "St. Louis") and hazard *names* ("Inland Flooding") are fine;
# only identifier-shaped text fails.

TOOL_NAMES = ("get_hubs", "get_metrics", "rank_hubs", "compare_hubs", "analyze_hub")
INLINE_CODE_RE = re.compile(r"`([^`\n]{1,80})`")
SNAKE_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")  # snake_case token
KEY_RE = re.compile(r"^[a-z][a-z0-9_]*:[\w.\-]+$")  # column key such as metric_id:2025
EVIDENCE_ID_RE = re.compile(r"(?<![\w.-])E\d{1,3}(?![\w-])")  # E1, E12: linked through components
RECENCY_RE = re.compile(
    r"\b(?:until|till|through|thru|up to|up until|to|as of|including)\s+"
    r"(?:yesterday|today|now|the present(?: day)?|present)\b"
    r"|\bup[- ]to[- ]date\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Identifiers:
    """Internal identifiers that must not appear in user-facing text (QA-10)."""

    metric_ids: frozenset[str]
    hub_ids: frozenset[str]
    tokens: frozenset[str]  # period tokens, tool names, matrix kinds, cell statuses
    hazard_codes: frozenset[str] = frozenset()  # FEMA codes (HRCN): the hazard's display name is required

    @property
    def snake(self) -> set[str]:
        return {i for i in self.metric_ids | self.hub_ids | self.tokens if "_" in i}

    @property
    def all(self) -> frozenset[str]:
        return self.metric_ids | self.hub_ids | self.tokens


def identifiers(hub_ids: Iterable[str], extra_tokens: Iterable[str] = ()) -> Identifiers:
    from app.contracts import CellStatus, HazardCode, MatrixKind, RelativePeriod

    tokens = {
        *(p.value for p in RelativePeriod),
        *TOOL_NAMES,
        *(k.value for k in MatrixKind),
        *(s.value for s in CellStatus if "_" in s.value),
        *extra_tokens,
    }
    return Identifiers(
        metric_ids=frozenset(metrics.REGISTRY),
        hub_ids=frozenset(hub_ids),
        tokens=frozenset(tokens),
        hazard_codes=frozenset(h.value for h in HazardCode),
    )


def internal_identifiers(text: str, ids: Identifiers) -> list[str]:
    """Identifier-shaped text in a user-facing field (QA-10):
    - a known snake_case identifier anywhere (`snowfall_days`, `last_n_years`, `st_louis`, and so column keys
      such as `snowfall_days:2025`); any snake_case or `key:value` token in inline code; a known identifier in
      inline code (`denver`); a bare hub id in parentheses or brackets ("(denver)");
    - a FEMA hazard code (HRCN, IFLD), in any position: answers use the hazard's display name;
    - an evidence id (E1): evidence is linked through components and `evidence_ids`, not cited in prose.
    Hub names, hazard names, metric labels and the words of ordinary prose pass."""
    found: list[str] = []
    for m in INLINE_CODE_RE.finditer(text):
        code = m.group(1).strip()
        words = re.findall(r"[a-z][a-z0-9_]*", code)
        if SNAKE_RE.match(code) or KEY_RE.match(code) or any(w in ids.all for w in words):
            found.append(code)
    for ident in sorted(ids.snake, key=len, reverse=True):
        if re.search(rf"(?<![\w-]){re.escape(ident)}(?![\w-])", text):
            found.append(ident)
    for hub_id in ids.hub_ids:
        if re.search(rf"[(\[]\s*{re.escape(hub_id)}\s*[)\]]", text):
            found.append(hub_id)
    for code in sorted(ids.hazard_codes):
        if re.search(rf"(?<![\w:-]){code}(?![\w-])", text):
            found.append(code)
    found.extend(EVIDENCE_ID_RE.findall(text))
    return list(dict.fromkeys(found))


# [D69, P4] A final answer that only announces a retrieval ("I need to pull Denver's data before I can tell
# you") instead of giving one. First person + an intention + a retrieval verb; "let me know", "I can check" or
# "once you tell me" never match, so clarification questions and refusals pass.
FETCH_PROMISE_RE = re.compile(
    r"\b(?:I\s+(?:need|have|want|would\s+need)\s+to|I(?:'ll|\s+will|\s+must|\s+am\s+going\s+to|'m\s+going\s+to)"
    r"|let\s+me|first,?\s+I(?:'ll|\s+will)?)\s+(?:first\s+|now\s+|quickly\s+)?"
    r"(?:pull|fetch|retrieve|look\s+up|query|gather|load|obtain|download)\b",
    re.IGNORECASE,
)


def fetch_promises(text: str) -> list[str]:
    """Announcements of a data retrieval that has not happened (used only for answers citing no evidence)."""
    return list(dict.fromkeys(m.group(0) for m in FETCH_PROMISE_RE.finditer(text)))


def recency_claims(text: str) -> list[str]:
    """Claims that weather data runs until today / yesterday / the present or is up to date (QA-12). ERA5 is
    published about 5 days late; the answer must state the effective period and coverage as computed (D33)."""
    return list(dict.fromkeys(m.group(0) for m in RECENCY_RE.finditer(text)))


# =========================================================================== comparisons (M4b, D36 gap)

VS_RE = re.compile(
    r"(?<![\w.,])(-?\d[\d,]*(?:\.\d+)?)\s*(?:%|[a-zA-Z/%.\- ]{0,24}?)?\s*"
    r"(?:vs\.?|versus|compared (?:with|to)|against)\s*(-?\d[\d,]*(?:\.\d+)?)",
    re.IGNORECASE,
)
MORE_RE = re.compile(r"\b(?:exceed\w*|higher|more|greater|larger|above|outpac\w*|surpass\w*)\b", re.I)
LESS_RE = re.compile(r"\b(?:lower|less|fewer|smaller|below|trail\w*)\b", re.I)


def hub_values(matrices: Sequence[Matrix]) -> dict[str, set[float]]:
    """Every cell value per hub across the cited evidence (rows and exclusions, all periods)."""
    values: dict[str, set[float]] = {}
    for m in matrices:
        for row in m.rows:
            values.setdefault(row.hub_id, set()).update(
                c.value for c in row.cells.values() if c.value is not None
            )
        for e in m.excluded:
            values.setdefault(e.hub_id, set()).update(
                c.value for c in e.cells.values() if c.value is not None
            )
    return values


def _near(token: str, values: set[float]) -> bool:
    number = float(token.replace(",", ""))
    decimals = len(token.split(".")[1]) if "." in token else 0
    tolerance = 0.5 * 10 ** (-decimals) + 1e-9
    return any(abs(v - number) <= tolerance for v in values)


def misattributed_comparisons(text: str, allowed: Allowed, values: dict[str, set[float]]) -> list[str]:
    """Explicit two-hub comparisons "X <comparative> Y (a vs b)" that contradict the evidence (D36 gap):
    the two values are attributed to the wrong hubs (a is Y's value and b is X's, but not the other way), or
    the comparative word disagrees with a and b ("exceeded" with a < b). Only sentences that name exactly two
    hubs and give one "a vs b" pair are checked, so ordinary prose is never flagged."""
    problems: list[str] = []
    for raw in sentences(text, allowed):
        sentence = DATE_RE.sub(lambda m: " " * len(m.group(0)), raw)
        pairs = list(VS_RE.finditer(sentence))
        low = sentence.lower()
        positions = {
            h: min(low.find(n) for n in names if n and n in low)
            for h, names in allowed.hub_names.items()
            if any(n and n in low for n in names)
        }
        if len(pairs) != 1 or len(positions) != 2:
            continue
        first, second = sorted(positions, key=positions.__getitem__)
        a, b = pairs[0].group(1), pairs[0].group(2)
        v1, v2 = values.get(first, set()), values.get(second, set())
        swapped = not (_near(a, v1) and _near(b, v2)) and _near(a, v2) and _near(b, v1)
        x, y = float(a.replace(",", "")), float(b.replace(",", ""))
        before = sentence[: pairs[0].start()]
        more, less = bool(MORE_RE.search(before)), bool(LESS_RE.search(before))
        contradicted = (more and not less and x < y) or (less and not more and x > y)
        if swapped or contradicted:
            problems.append(sentence.strip())
    return problems
