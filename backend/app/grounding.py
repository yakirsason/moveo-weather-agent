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
- [M12, D73] arithmetic claims: a number written as a sum ("combined", "together", "a total of"), a difference
  ("21 more days than", "higher by", "a gap of") or a ratio ("1.5 times", "twice as", "20% higher") must be a
  value the evidence holds as such (aggregate and category totals, weather totals and counts, series changes,
  shares, coverage), never one the model computed, even when it happens to equal another evidence value.
- [M12, D73] category totals (`HubBreakdownContext.category_totals`) are context-only values: one cited
  without a component of its evidence, or attributed to anything but its category (or to only some of the
  category's hazards), is unsupported.
- [M12, D73, P5] a rank claim whose subject is a pronoun or implicit ("Its index ranks 5th of 8, and Houston
  ... have higher") may also belong to the hub of the previous hub-naming sentence or the answer's focus hub
  (the hub of a cited breakdown). The hint quotes the failing sentence.
- [D79] the unit phrase "per $1M" (of building value) is a unit, not a claim; "<$0.01" (a value below the
  display floor) is accepted when the evidence holds such a value.
- [D83] named storms and dated events ("Hurricane Irma", "the 2021 Texas freeze") that neither the user's
  questions nor the cited evidence contain: the tools never report individual events (`named_events`).
A claim that fails is returned with its text so the validator can ask the model for a correction.

[D79] `round_to_shown` replaces a cited cell's raw value written at more precision than the components show
("0.121905") by its displayed text ("0.122") after validation, so prose never shows more digits than the
table.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from app import metrics
from app.contracts import (
    Category,
    Cell,
    CellStatus,
    Column,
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
# [D79] "$1M" / "$1 million" in "per $1M of building value" is the unit of the building-loss values, not a
# number claim: its "1" is masked (same length, so spans stay aligned) before numbers are checked.
PER_MILLION_RE = re.compile(r"\$\s?(1)(?=\s?(?:M\b|mn\b|million\b))", re.IGNORECASE)


def mask_unit_phrases(text: str) -> str:
    """[D79] Blank the "1" of "$1M" / "$1 million" (the $ per $1M unit) with a letter: not a number."""
    return PER_MILLION_RE.sub(lambda m: m.group(0).replace("1", "x"), text)


@dataclass(frozen=True)
class CategoryTotal:
    """[M12] A category building-loss index held only in a breakdown's context (not a cell)."""

    value: float
    category: Category
    evidence_id: str | None


@dataclass
class Allowed:
    values: set[float] = field(default_factory=set)
    ranks: dict[str, set[tuple[int, int | None]]] = field(default_factory=dict)  # hub_id -> (rank, of)
    hub_names: dict[str, list[str]] = field(default_factory=dict)  # hub_id -> lowercase names
    # [M12] values the evidence holds as results of arithmetic, per kind of arithmetic claim: "sum" (aggregate
    # and category totals, weather totals and counts over a period), "difference" (series changes, missing
    # days), "ratio" (shares, coverage %). Numbers from the user's question count for every kind.
    derived: dict[str, set[float]] = field(
        default_factory=lambda: {"sum": set(), "difference": set(), "ratio": set()}
    )
    category_totals: list[CategoryTotal] = field(default_factory=list)
    focus_hubs: list[str] = field(default_factory=list)  # hubs of cited breakdowns (P5 antecedent)

    def add(self, *values: float | None) -> None:
        for v in values:
            if v is not None:
                self.values.add(float(v))
                self.values.add(abs(float(v)))

    def add_derived(self, kind: str, *values: float | None) -> None:
        for v in values:
            if v is not None:
                self.derived[kind].add(float(v))
                self.derived[kind].add(abs(float(v)))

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
        allowed.add_derived("sum", cov.valid_days, cov.expected_days)
        allowed.add_derived("difference", cov.expected_days - cov.valid_days)
        if cov.expected_days:
            allowed.add(cov.valid_days / cov.expected_days * 100)
            allowed.add_derived("ratio", cov.valid_days / cov.expected_days * 100)


def allowed_from(
    matrices: Sequence[Matrix], extra_text: Iterable[str] = (), extra_values: Iterable[float] = ()
) -> Allowed:
    allowed = Allowed()
    allowed.add(0, *extra_values)
    allowed.add_derived("sum", *extra_values)  # counts: "a total of 8 hubs", "all 10 hazards together"
    for text in extra_text:
        numbers = _numbers_in(DATE_RE.sub(" ", text))
        allowed.add(*numbers)
        for kind in allowed.derived:  # the user's own numbers ("30 more days than ...") are not computed
            allowed.add_derived(kind, *numbers)
    for m in matrices:
        for snap in m.hub_snapshots:
            names = {snap.name.lower(), snap.name.split(",")[0].lower(), snap.hub_id.replace("_", " ")}
            allowed.hub_names.setdefault(snap.hub_id, sorted(names))
        hubs = {r.hub_id for r in m.rows}
        allowed.add(len(m.rows), len(hubs), len(m.excluded), len(hubs) + len(m.excluded), len(m.columns))
        allowed.add_derived("sum", len(m.rows), len(hubs), len(hubs) + len(m.excluded))
        for column in m.columns:
            allowed.add(*_numbers_in(DATE_RE.sub(" ", f"{column.label} {column.unit}")))
            if column.period is not None:
                allowed.add((column.period.end - column.period.start).days + 1)
            for rng in (column.period, column.requested_period):  # D51: "1 Jan – 1 Dec 2026" in prose
                if rng is not None:
                    allowed.add(rng.start.day, rng.end.day, rng.start.year, rng.end.year)
        totals = {c.key for c in m.columns if _is_total(c)}
        floors = {
            c.key: rule.floor for c in m.columns if (rule := metrics.DISPLAY_RULES.get(c.unit)) and rule.floor
        }
        for row in m.rows:
            for key, cell in row.cells.items():
                _add_cell(allowed, cell)
                if key in totals:
                    allowed.add_derived("sum", cell.value)
                _add_floor(allowed, cell, floors.get(key))
            if row.rank is not None:
                of = m.context.ranked_count if isinstance(m.context, RankingContext) else None
                allowed.add_rank(row.hub_id, row.rank, of or len(m.rows))
        for exclusion in m.excluded:
            for key, cell in exclusion.cells.items():
                _add_cell(allowed, cell)
                if key in totals:
                    allowed.add_derived("sum", cell.value)
                _add_floor(allowed, cell, floors.get(key))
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
                allowed.add_derived("ratio", d.share * 100, d.share)
        if isinstance(ctx, ComparisonContext):
            for key, leaders in ctx.highest.items():
                comparable = [r for r in m.rows if r.cells[key].value is not None]
                comparable = [r for r in comparable if r.hub_id not in ctx.not_comparable.get(key, [])]
                for hub_id in leaders:
                    allowed.add_rank(hub_id, 1, len(comparable))
            for per_hub in ctx.dominant.values():
                for d in per_hub.values():
                    allowed.add(d.share * 100, d.share)
                    allowed.add_derived("ratio", d.share * 100, d.share)
        if isinstance(ctx, HubBreakdownContext):
            if ctx.hub_id not in allowed.focus_hubs:
                allowed.focus_hubs.append(ctx.hub_id)
            if ctx.index is not None:
                _add_cell(allowed, ctx.index)
                allowed.add_derived("sum", ctx.index.value)
            if ctx.index_rank is not None:
                allowed.add_rank(ctx.hub_id, ctx.index_rank.rank, ctx.index_rank.of)
            for r in ctx.hazard_ranks.values():
                allowed.add_rank(ctx.hub_id, r.rank, r.of)
            if ctx.dominant is not None:
                allowed.add(ctx.dominant.share * 100, ctx.dominant.share)
                allowed.add_derived("ratio", ctx.dominant.share * 100, ctx.dominant.share)
            for share in ctx.shares.values():
                allowed.add(share * 100, share)
                allowed.add_derived("ratio", share * 100, share)
            for category, cell in ctx.category_totals.items():
                # [M12] context-only: checked by `_category_problem`, never added to `values`
                if cell.value is not None:
                    allowed.category_totals.append(CategoryTotal(cell.value, category, m.evidence_id))
                    allowed.add_derived("sum", cell.value)
            allowed.add(len(ctx.peer_hub_ids))
        if isinstance(ctx, TimeSeriesContext):
            allowed.add(len(ctx.period_labels))
            for st in ctx.period_stats:
                allowed.add(st.first, st.last, st.change, st.min, st.max, st.periods_with_value)
                allowed.add_derived("difference", st.change)
    return allowed


def _add_floor(allowed: Allowed, cell: Cell, floor: float | None) -> None:
    """[D79] A value shown as "<0.01" may be written so: the floor counts as held when such a value exists."""
    if floor is not None and cell.value is not None and 0 < abs(cell.value) < floor:
        allowed.add(floor)


def _is_total(column: Column) -> bool:
    """[M12] A column whose values are engine-computed totals: the building-loss index (a sum of hazards), an
    expected annual loss over a category or all hazards, and every weather metric (a count, sum, share or
    extreme over the period's days). Single-hazard FEMA values are not totals."""
    if column.metric_id == "aggregate_building_loss_rate":
        return True
    if column.metric_id == "building_expected_annual_loss":
        return column.hazard is None
    return metrics.is_weather(column.metric_id)


def _matches_in(token: float, decimals: int, scale: float, pool: Iterable[float]) -> bool:
    shown = token * scale
    tolerance = 0.5 * 10 ** (-decimals) * scale
    return any(abs(v - shown) <= tolerance + 1e-9 * max(abs(v), 1.0) for v in pool)


def _matches(token: float, decimals: int, scale: float, allowed: Allowed) -> bool:
    return _matches_in(token, decimals, scale, allowed.values)


def _hub_positions(sentence: str, allowed: Allowed) -> dict[str, int]:
    """Hubs named in the sentence, with the position of their first mention."""
    low = sentence.lower()
    found: dict[str, int] = {}
    for hub_id, names in allowed.hub_names.items():
        spots = [low.find(n) for n in names if n and n in low]
        if spots:
            found[hub_id] = min(spots)
    return found


def _hubs_in(sentence: str, allowed: Allowed) -> list[str]:
    return list(_hub_positions(sentence, allowed))


def _rank_ok(rank: int, of: int | None, hubs: Sequence[str], allowed: Allowed) -> bool:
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
            re.escape(name).replace("\\.", "[.․]"),
            lambda m: m.group(0).replace(".", _DOT),
            masked,
            flags=re.IGNORECASE,
        )
    return [m.group(0).replace(_DOT, ".") for m in SENTENCE_RE.finditer(masked)]


# [M12, P5] A rank claim whose subject is a pronoun ("Its index ranks 5th of 8, and Houston ... have higher")
# refers to the hub of an earlier sentence, not to the hubs the sentence names after it.
PRONOUN_RE = re.compile(
    r"\b(?:it|its|it['’]s|this hub|that hub|the hub|this location|that location|the location|this site"
    r"|the site|this county|the county)\b",
    re.IGNORECASE,
)

# [M12, D73] Arithmetic claims: the number right after a sum phrase, after "<comparative> ... by" or
# "difference of", or right before "more/fewer", "<comparative> ... than", "times", "x", "-fold" or
# "% higher".
_APPROX = r"(?:(?:about|around|roughly|nearly|almost|approximately|some|just|only|over|under|a|an)\s+)*"
_UNIT = (
    r"(?:%/yr|percent(?:age)?\s+points?|points?|pp|days?(?:/yr)?|cm|mm|km/h|USD(?:/yr)?|events?(?:/yr)?"
    r"|event-days(?:/yr)?"
    r"|per\s+\$x\s?(?:M|mn|million)(?:\s+(?:of\s+)?(?:county\s+)?building\s+value)?(?:\s+(?:per|a)\s+year|/yr)?)"
)
_COMPARATIVE = r"(?:higher|lower|greater|larger|smaller|less|more|fewer)"
SUM_BEFORE_RE = re.compile(
    r"\b(?:combined|together|in\s+total|totall?ing|altogether|add(?:s|ed|ing)?\s+up\s+to"
    r"|sum(?:s|med)?\s+(?:up\s+)?to|(?:a|the)\s+(?:combined\s+)?(?:total|sum)\s+of)\b[^.;:,()\d\n]{0,40}$",
    re.IGNORECASE,
)
DIFF_BEFORE_RE = re.compile(
    r"\b(?:higher|lower|more|less|greater|larger|smaller|exceed(?:s|ed|ing)?|outpac\w*|surpass\w*|trail\w*"
    r"|leads?|ahead|behind|rose|fell|grew|increased|decreased|dropped|declined)\b"
    rf"(?:\s+[^\s.;:,()\d]+){{0,3}}?\s+by\s+{_APPROX}\$?$"  # [D79] "by $7 per $1M"
    rf"|\b(?:difference|gap|spread|margin|increase|decrease|rise|drop|decline|change|lead)\s+of\s+{_APPROX}\$?$",
    re.IGNORECASE,
)
DIFF_AFTER_RE = re.compile(
    rf"^\s*(?:{_UNIT}\s+)?(?:more|fewer)\b"
    rf"|^\s*(?:{_UNIT}\s*)?{_COMPARATIVE}\b(?:\s+[^\s.;:,()\d]+){{0,4}}?\s+than\b",
    re.IGNORECASE,
)
RATIO_AFTER_RE = re.compile(
    r"^\s*(?:x\b|×|-?fold\b)"
    r"|^\s*times\s+(?:as|higher|more|larger|greater|lower|smaller|less|the|that|than|over)\b"
    r"|^\s*(?:%|percent)(?!\s*/)\s+(?:higher|lower|more|less|greater|larger|smaller|above|below)\b",
    re.IGNORECASE,
)
WORD_RATIO_RE = re.compile(
    r"\b(?i:twice|double|triple|treble|quadruple)\s+(?:(?i:as|the|that|than|what)\b|[A-Z]\w*)"
    r"|\b(?i:half\s+as)\b"
)


def _arithmetic(clean: str, start: int, end: int) -> str | None:
    """The kind of arithmetic claim a number at clean[start:end] makes ("sum", "difference", "ratio"), or None
    for a plain value."""
    before, after = clean[max(0, start - 80) : start], clean[end : end + 60]
    if RATIO_AFTER_RE.match(after):
        return "ratio"
    if DIFF_AFTER_RE.match(after) or DIFF_BEFORE_RE.search(before):
        return "difference"
    if SUM_BEFORE_RE.search(before):
        return "sum"
    return None


def _rank_pool(
    start: int, clean: str, positions: dict[str, int], previous_hubs: list[str], allowed: Allowed
) -> list[str]:
    """Hubs a rank claim at `start` may belong to: those the sentence names (empty: any hub), plus, when no
    hub is named before the claim or a pronoun is its subject, the hubs of the previous hub-naming sentence
    and the answer's focus hubs (P5). It only ever widens the sentence's own hubs."""
    if not positions:
        return []
    pool = list(positions)
    if not any(p < start for p in positions.values()) or PRONOUN_RE.search(clean[:start]):
        pool += previous_hubs + allowed.focus_hubs
    return list(dict.fromkeys(pool))


def _held(token: float, decimals: int, scale: float, pool: Iterable[float]) -> bool:
    """The number (read with or without its scale word) is one of `pool` at the written precision."""
    values = list(pool)
    return _matches_in(token, decimals, scale, values) or _matches_in(token, decimals, 1.0, values)


@dataclass(frozen=True)
class Claim:
    """[M12] One unsupported claim: its text, the sentence it was found in (quoted in the repair hint), its
    kind (number | rank | arithmetic | category), the hubs a rank claim may belong to (empty: any hub) and a
    detail for the hint."""

    text: str
    sentence: str
    kind: str
    hubs: tuple[str, ...] = ()
    detail: str = ""


def _hazard_names(category: Category) -> list[str]:
    return [metrics.HAZARD_LABELS[h] for h in metrics.CATEGORY_HAZARDS[category]]


def _category_problem(
    sentence: str, start: int, totals: list[CategoryTotal], shown: set[str] | None
) -> str | None:
    """[M12, D73] A number that only a breakdown's category total holds must be attributed to that category
    by name, not grouped with only some of its hazards ("Severe Storm (Hail and Tornado): 0.0493" omits Strong
    Wind; two or more of its hazards listed before the number, but not all), and shown by a component of its
    evidence. Naming one hazard as the leader ("Winter hazards total 0.000695, led by Ice Storm") is fine."""
    low = sentence.lower().replace("-", " ")
    before = low[:start]
    without_hazards = low
    for label in metrics.HAZARD_LABELS.values():
        without_hazards = without_hazards.replace(label.lower(), " ")
    problems: list[str] = []
    for total in totals:
        names = _hazard_names(total.category)
        hazards = " + ".join(names)
        eid = total.evidence_id or "the breakdown"
        named = [n for n in names if n.lower() in before]
        if total.category.value.lower() not in without_hazards:
            problems.append(
                f"it is the {total.category.value} category total of {eid} ({hazards}); name the category "
                "and its hazards, or cite the per-hazard values instead"
            )
        elif 1 < len(named) < len(names):
            problems.append(
                f"the {total.category.value} category total of {eid} sums {hazards}, not only "
                f"{' + '.join(named)}; group the hazards as the category does"
            )
        elif shown is not None and total.evidence_id not in shown:
            problems.append(
                f"it is the {total.category.value} category total of {eid}, which no component of this "
                f"answer shows; add a component of {eid} (the breakdown shows its category totals)"
            )
        else:
            return None
    return problems[0] if problems else None


def check_claims(text: str, allowed: Allowed, shown_evidence: Iterable[str] | None = None) -> list[Claim]:
    """Number, rank, arithmetic and category-total claims in `text` that the evidence does not support, with
    the sentence each was found in (empty list = grounded). `shown_evidence`: the evidence ids the answer's
    components show (a context-only category total must be shown); None skips that check."""
    shown = set(shown_evidence) if shown_evidence is not None else None
    problems: list[Claim] = []
    text = ENUMERATION_RE.sub(" ", text)  # "1. Hurricane", "### 2. Flood": list numbering, not claims
    previous_hubs: list[str] = []  # P5: hubs of the latest sentence that named any
    for sentence in sentences(text, allowed):
        quoted = " ".join(sentence.split())
        clean = mask_unit_phrases(mask_calendar_days(DATE_RE.sub(lambda m: " " * len(m.group(0)), sentence)))
        positions = _hub_positions(clean, allowed)
        named = list(positions)

        consumed: list[tuple[int, int]] = []
        for m in PAIR_RE.finditer(clean):
            rank, of = int(m.group(1)), int(m.group(2))
            pool = _rank_pool(m.start(), clean, positions, previous_hubs, allowed)
            is_rank = _rank_ok(rank, of, pool, allowed)
            is_count = (
                _matches(rank, 0, 1, allowed)
                and _matches(of, 0, 1, allowed)
                and not re.search(r"\d(?:st|nd|rd|th)|#", m.group(0))
            )
            if not (is_rank or is_count):
                problems.append(Claim(m.group(0).strip(), quoted, "rank", tuple(pool)))
            consumed.append(m.span())
        for m in RANK_RE.finditer(clean):
            if any(a <= m.start() < b for a, b in consumed):
                continue
            rank = int(next(g for g in m.groups() if g))
            if 1900 <= rank <= 2100 and "#" not in m.group(0):  # "the 2020s", years
                continue
            pool = _rank_pool(m.start(), clean, positions, previous_hubs, allowed)
            if not _rank_ok(rank, None, pool, allowed):
                problems.append(Claim(m.group(0).strip(), quoted, "rank", tuple(pool)))
            consumed.append(m.span())
        for m in WORD_RANK_RE.finditer(clean):
            word = (m.group(1) or m.group(2)).lower()
            if word == "first":
                continue  # "first" is too common in plain prose to police
            pool = _rank_pool(m.start(), clean, positions, previous_hubs, allowed)
            if not _rank_ok(ORDINAL_WORDS[word], None, pool, allowed):
                problems.append(Claim(m.group(0).strip(), quoted, "rank", tuple(pool)))
        for m in WORD_RATIO_RE.finditer(clean):  # "twice as high", "double Chicago's": a computed ratio
            problems.append(Claim(m.group(0).strip(), quoted, "arithmetic", detail="ratio"))
        for m in NUMBER_RE.finditer(clean):
            if any(a <= m.start() < b for a, b in consumed):
                continue
            digits, frac = m.group(1).replace(",", ""), m.group(2) or ""
            token = float(digits + frac)
            decimals = len(frac) - 1 if frac else 0
            if not frac and 1900 <= token <= 2100:  # calendar years
                continue
            zeros = len(digits) - len(digits.rstrip("0"))
            if not frac and zeros and len(digits) > zeros and clean[m.start() - 1 : m.start()] == "$":
                # [D79] a dollar amount rounded to tens or hundreds ("$1,400" for $1,419 per $1M) is a display
                # rounding, as "0.14" was for 0.1419 %/yr; counts and other units stay exact
                decimals = -zeros
            scale_match = SCALE_RE.match(clean, m.end())
            scale = SCALES[scale_match.group(1).lower()] if scale_match else 1.0
            claim = m.group(0) + (scale_match.group(0) if scale_match else "")

            in_values = _held(token, decimals, scale, allowed.values)
            totals = [t for t in allowed.category_totals if _held(token, decimals, scale, [t.value])]
            kind = _arithmetic(clean, m.start(), m.end())
            if kind is not None and not _held(token, decimals, scale, allowed.derived[kind]):
                problems.append(Claim(claim, quoted, "arithmetic", detail=kind))
                continue
            if kind is None and not in_values and not totals:
                problems.append(Claim(claim, quoted, "number"))
                continue
            if not in_values and totals:
                detail = _category_problem(clean, m.start(), totals, shown)
                if detail:
                    problems.append(Claim(claim, quoted, "category", detail=detail))
        if named:
            previous_hubs = named
    return problems


def unsupported_claims(text: str, allowed: Allowed, shown_evidence: Iterable[str] | None = None) -> list[str]:
    """Number and rank claims in `text` that the evidence does not support (empty list = grounded)."""
    return list(dict.fromkeys(c.text for c in check_claims(text, allowed, shown_evidence)))


ARITHMETIC_HINT = {
    "sum": "a sum",
    "difference": "a difference",
    "ratio": "a ratio",
}


def claim_hints(
    text: str,
    claims: list[str],
    allowed: Allowed,
    limit: int = 6,
    shown_evidence: Iterable[str] | None = None,
) -> list[str]:
    """[M4b] What the evidence does support, per rejected claim, so one corrective retry is enough (the output
    gets a single repair): the ranks of the hubs the claim's sentence refers to, or the closest values.
    [M12, P5] Each hint quotes the sentence the claim failed in, not the first one with the same text."""
    hints: list[str] = []
    details: dict[str, Claim] = {}
    for c in check_claims(text, allowed, shown_evidence):
        details.setdefault(c.text, c)
    for claim in claims[:limit]:
        detail = details.get(claim)
        where = f' in "{_cut(detail.sentence)}"' if detail else ""
        if detail is not None and detail.kind == "arithmetic":
            what = ARITHMETIC_HINT.get(detail.detail, "a computed value")
            hints.append(
                f"'{claim}'{where} is {what} that no evidence holds: state the evidence values themselves "
                "(or a total the evidence holds) instead"
            )
            continue
        if detail is not None and detail.kind == "category":
            hints.append(f"'{claim}'{where}: {detail.detail}")
            continue
        if (detail is not None and detail.kind == "rank") or (
            detail is None and (PAIR_RE.search(claim) or RANK_RE.search(claim) or WORD_RANK_RE.search(claim))
        ):
            hubs = list(detail.hubs) if detail is not None and detail.hubs else sorted(allowed.ranks)
            ranks = [
                f"{h} "
                + ", ".join(f"{r} of {o}" if o else str(r) for r, o in sorted(allowed.ranks.get(h, set())))
                for h in hubs
                if allowed.ranks.get(h)
            ]
            hints.append(f"'{claim}'{where}: ranks in the evidence: {'; '.join(ranks) or 'none'}")
            continue
        numbers = _numbers_in(claim)
        if not numbers:
            continue
        token = numbers[0]
        closest = sorted(allowed.values, key=lambda v: abs(v - token) / max(abs(token), 1e-9))[:3]
        shown = ", ".join(f"{v:.6g}" for v in closest)
        hints.append(f"'{claim}'{where}: closest values in the evidence: {shown}")
    return hints


def _cut(sentence: str, limit: int = 200) -> str:
    return sentence if len(sentence) <= limit else sentence[: limit - 1].rstrip() + "…"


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
    r"(?<![\w.,])(-?\d[\d,]*(?:\.\d+)?)\s*(?:%|[a-zA-Z/%.\-$ ]{0,40}?)?\s*"
    r"(?:vs\.?|versus|compared (?:with|to)|against)\s*\$?(-?\d[\d,]*(?:\.\d+)?)",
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
        sentence = mask_unit_phrases(DATE_RE.sub(lambda m: " " * len(m.group(0)), raw))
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


# =========================================================================== displayed precision (D79)


def shown_values(matrices: Sequence[Matrix]) -> list[tuple[float, str]]:
    """[D79] (raw value, displayed text) of every valued cell of the cited evidence: rows, exclusions, and a
    breakdown's index and category totals (shown with the loss column's rule)."""
    pairs: list[tuple[float, str]] = []

    def add(cell: Cell | None, unit: str, decimals: int) -> None:
        if cell is not None and cell.value is not None and cell.status == CellStatus.VALUE:
            pairs.append((cell.value, metrics.format_display(cell.value, unit, decimals)))

    for m in matrices:
        columns = {c.key: c for c in m.columns}
        for cells in [r.cells for r in m.rows] + [e.cells for e in m.excluded]:
            for key, cell in cells.items():
                column = columns.get(key)
                if column is not None:
                    add(cell, column.unit, column.decimals)
        ctx = m.context
        if isinstance(ctx, HubBreakdownContext):
            loss = next((c for c in m.columns if c.metric_id == "building_loss_rate"), None)
            unit = loss.unit if loss else metrics.LOSS_PER_MILLION_UNIT
            decimals = loss.decimals if loss else metrics.REGISTRY["building_loss_rate"].decimals
            for cell in [ctx.index, *ctx.category_totals.values()]:
                add(cell, unit, decimals)
    return pairs


def _decimals_of(shown: str) -> int:
    match = re.search(r"\.(\d+)", shown)
    return len(match.group(1)) if match else 0


def round_to_shown(text: str, pairs: Sequence[tuple[float, str]], protected: Iterable[str] = ()) -> str:
    """[D79] `text` with every number that is a cited cell's raw value written at more decimals than the
    cell's displayed text ("0.121905" where the table shows "0.122"; "1893.42" where it shows "1,893")
    replaced by that displayed text. Only numbers with decimals that equal one cell's value at their own
    precision and have exactly one displayed text are replaced; numbers in `protected` texts (the user's
    question), dates, numbers glued to a word and numbers with a scale word are never touched. Idempotent.
    Deterministic, no model call."""
    if not text or not pairs:
        return text
    keep = {m.group(0).lstrip("-") for t in protected for m in NUMBER_RE.finditer(t)}
    masked = mask_calendar_days(DATE_RE.sub(lambda m: " " * len(m.group(0)), text))
    out: list[str] = []
    last = 0
    for m in NUMBER_RE.finditer(masked):
        frac = m.group(2)
        if not frac:
            continue
        start, end = m.start(1), m.end(2)
        token = text[start:end]
        if token in keep or SCALE_RE.match(masked, end):
            continue
        decimals = len(frac) - 1
        value = float(token.replace(",", ""))
        tolerance = 0.5 * 10 ** (-decimals)
        candidates = {
            shown.lstrip("-")
            for raw, shown in pairs
            if abs(abs(raw) - value) <= tolerance + 1e-12 * max(abs(raw), 1.0)
            and _decimals_of(shown) < decimals
        }
        if len(candidates) != 1:
            continue
        shown = candidates.pop()
        if shown.startswith("<") and start > 0 and text[start - 1] == "$":  # "$0.000563" -> "<$0.01"
            start, shown = start - 1, "<$" + shown[1:]
        out.append(text[last:start])
        out.append(shown)
        last = end
    out.append(text[last:])
    return "".join(out)


# =========================================================================== named weather events (D83)
# The tools report FEMA long-run estimates and ERA5 daily history, never individual storms or dated events, so
# "driven by Hurricane Irma" or "the 2021 Texas freeze" is an unsupported attribution (D76 rule, deployed
# answer). Kept narrow: a storm-type word followed by a capitalised name, or "the <year> <event noun>". Hazard
# names ("Hurricane", "Winter Weather", "Ice Storm", "Severe Storm"), title-case labels ("Hurricane Loss",
# "Severe Storm Frequency") and anything the user's questions or the cited evidence contain pass.

_STORM_TYPE = (
    r"(?:[Hh]urricanes?|[Tt]ropical\s+[Ss]torms?|[Ww]inter\s+[Ss]torms?|[Ss]uperstorms?|[Tt]yphoons?"
    r"|[Cc]yclones?|[Ss]torms?)"
)
NAMED_STORM_RE = re.compile(rf"\b{_STORM_TYPE}\s+([A-Z][a-z]{{2,}})\b")
YEAR_EVENT_RE = re.compile(
    r"\b[Tt]he\s+(?:19|20)\d{2}\s+(?:[A-Z][a-z]+\s+){0,2}"
    r"(?:freeze|blizzard|derecho|polar\s+vortex|(?:tornado|storm|flood|ice\s+storm|winter\s+storm)\s+outbreak)\b"
)
# Title-case words that follow a storm-type word in labels, headings and prose without naming a storm.
NOT_A_STORM_NAME = frozenset(
    """Activity Alley Alleys Analysis And Annual Are Assessment Belt Building Category Coast Coastal
    Comparison Concerns Context Count Counts Damage Damages Data Day Days Disruption Dominance
    Driver Drivers Event Events Exposure Exposures For Flood Flooding Frequency Frequencies From
    Hazard Hazards Has Hub Hubs Ice Impact Impacts Index Inland Insights Is Landfall Landfalls Level
    Levels Loss Losses Metric Metrics Mitigation Model Modelled Network Of Or Outlook Overview Path
    Paths Per Preparedness Profile Rate Rates Rank Ranks Record Records Region Resilience Risk Risks
    Season Seasons Severity Share Shares Strike Strikes Summary Surge Surges The Threat Threats
    Total Totals Track Tracks Value Values Was Watch Warning Warnings Wave Waves Weather Were Wind
    Winds With Zone Zones""".split()
)


def named_events(text: str, allowed_text: str = "") -> list[str]:
    """[D83] Named storms ("Hurricane Irma", "Tropical Storm Allison", "Winter Storm Uri") and dated events
    ("the 2021 Texas freeze") in `text` that `allowed_text` (the user's questions and the cited evidence) does
    not contain. The tools never report such events, so an answer may not attribute values to them."""
    allowed = allowed_text.lower()
    prose = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))  # headings
    found = [
        m.group(0)
        for m in NAMED_STORM_RE.finditer(prose)
        if m.group(1) not in NOT_A_STORM_NAME and not re.search(rf"\b{m.group(1).lower()}\b", allowed)
    ]
    found += [m.group(0) for m in YEAR_EVENT_RE.finditer(prose) if m.group(0).lower() not in allowed]
    return list(dict.fromkeys(" ".join(f.split()) for f in found))


# =========================================================================== repeated premise check (D83)
PREMISE_LABEL_RE = re.compile(r"^[\s*_#>]*premise(?:\s+check)?[\s*_]*:", re.IGNORECASE)
PARAGRAPH_BREAK_RE = re.compile(r"\n[ \t]*\n\s*")
REPEAT_RATIO = 0.85


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+(?:[.,][0-9]+)*", text.lower()))


def restates(text: str, premise: str) -> bool:
    """[D83] `text` repeats `premise` almost word for word (or is labelled as the premise check)."""
    from difflib import SequenceMatcher

    if PREMISE_LABEL_RE.match(text):
        return True
    a, b = _words(PREMISE_LABEL_RE.sub("", text)), _words(premise)
    if not a or not b:
        return False
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= REPEAT_RATIO


def without_repeated_premise(answer: str, premise: str | None) -> str:
    """[D83] The UI shows premise_check in its own box above the answer. When the answer's first
    paragraph repeats it (or is labelled "Premise check:"), that paragraph is dropped, provided the answer
    keeps at least one more paragraph. Removing text never adds a claim, so the validated grounding still
    holds. Idempotent."""
    if not premise or not answer:
        return answer
    lead = answer.lstrip()
    brk = PARAGRAPH_BREAK_RE.search(lead)
    if brk is None:
        return answer
    rest = lead[brk.end() :]
    if not rest.strip() or not restates(lead[: brk.start()], premise):
        return answer
    return rest
