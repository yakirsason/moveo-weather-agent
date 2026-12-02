"""Scripted analyst for `MODEL_ID=function:scripted`: a deterministic, keyword-driven stand-in for Gemini used
for no-key demos, UI development and browser E2E tests. It calls the real tools (so every number still comes
from the engine and stored evidence) and writes number-free narrative.

Pure: it decides the next step from a typed view of the conversation (`ScriptTurn`). `agent.py` adapts it to
Pydantic AI's FunctionModel, which keeps the `pydantic_ai` import boundary (A1) intact.

Rules (first match wins):
- `[scripted-fail]` fails before any tool (status `failed`); `[scripted-partial]` ranks, then fails
  (status `partial`).
- View change ("as a table", "as a bar chart", "only the top three") re-references the latest evidence.
- A threshold ("more than 30 freezing days last year") ranks the hubs that meet it by the building-loss index
  (`rank_hubs` with a numeric filter); the others are listed as excluded with their values.
- "why ... <hub>" explains a hub's drivers (`analyze_hub` breakdown when that tool exists, else the ranking).
- "compare <hub> and <hub>" (`compare_hubs` when available, else one `rank_hubs` per hazard).
- Weather words (snow, freezing, precipitation) use `compare_hubs` with a weather metric when the catalog has
  one; follow-ups such as "And 2024?" or "the last five years" reuse the previous weather request.
- Ranking words ("most at risk", "rank", "prioritize", "exposed") rank all hubs (category and region aware).
- Anything else gets a short help answer with starter suggestions.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, ConfigDict, Field

from app.contracts import AgentAnswer, Category, HazardCode, TableComponent
from app.metrics import HAZARD_LABELS

SCRIPTED_CAVEAT = (
    "Narrative written by the scripted demo model (no LLM); every number comes from the evidence."
)
STARTERS = [
    "Which distribution hubs are most at risk?",
    "Compare Miami and Houston",
    "What percentage of days in Denver last year had snowfall?",
]

# --------------------------------------------------------------------------- typed view of the conversation


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ResultRow(_Loose):
    hub_id: str
    hub_name: str
    period_label: str | None = None


class ResultPeriod(_Loose):
    start: str
    end: str


class ResultColumn(_Loose):
    key: str
    label: str
    metric_id: str
    period: ResultPeriod | None = None  # effective (clipped) period of a weather column
    requested_period: ResultPeriod | None = None  # set when the requested period was clipped (D33)


class Dominant(_Loose):
    hazard: HazardCode
    share: float


class ResultContext(_Loose):
    kind: str
    # ranking: hub_id -> dominant hazard; comparison: column key -> hub_id -> dominant hazard;
    # hub_breakdown: the hub's single dominant hazard
    dominant: dict[str, Dominant] | dict[str, dict[str, Dominant]] | Dominant | None = None

    def for_hub(self, hub_id: str) -> Dominant | None:
        """A ranking's dominant hazard for one hub (None for other result kinds)."""
        if isinstance(self.dominant, dict):
            found = self.dominant.get(hub_id)
            return found if isinstance(found, Dominant) else None
        return None


class ResultView(_Loose):
    """The compact Matrix the model receives (only the fields the script reads)."""

    evidence_id: str | None = None
    kind: str | None = None
    columns: list[ResultColumn] = Field(default_factory=list)
    rows: list[ResultRow] = Field(default_factory=list)
    context: ResultContext | None = None


class ToolResult(BaseModel):
    tool: str
    run: int = 0  # index of the user prompt (turn) the call belongs to
    args_json: str = "{}"
    result: ResultView | None = None  # None when the call was rejected


class HubRef(BaseModel):
    hub_id: str
    name: str


class ScriptTurn(BaseModel):
    prompt: str
    hubs: list[HubRef] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    metric_ids: list[str] = Field(default_factory=list)
    current: list[ToolResult] = Field(default_factory=list)  # tool results of this run
    earlier: list[ToolResult] = Field(default_factory=list)  # tool results of earlier runs, oldest first
    retries: int = 0


class ToolCallPlan(BaseModel):
    tool: str
    args_json: str


class ToolCalls(BaseModel):
    calls: list[ToolCallPlan]


class ScriptedFailure(BaseModel):
    message: str


ScriptStep = ToolCalls | AgentAnswer | ScriptedFailure

# --------------------------------------------------------------------------- vocabulary

_HAZARD_WORDS: dict[str, tuple[HazardCode, ...]] = {
    "hurricane": (HazardCode.HRCN,),
    "flood": (HazardCode.IFLD, HazardCode.CFLD),
    "tornado": (HazardCode.TRND,),
    "hail": (HazardCode.HAIL,),
    "wind": (HazardCode.SWND,),
    "heat": (HazardCode.HWAV,),
    "ice storm": (HazardCode.ISTM,),
    "cold": (HazardCode.CWAV,),
}
_CATEGORY_WORDS: dict[str, Category] = {
    "winter": Category.WINTER,
    "flood": Category.FLOOD,
    "hurricane": Category.HURRICANE,
    "severe storm": Category.SEVERE_STORM,
    "heat": Category.HEAT,
}
_REGIONS = ("Northeast", "Midwest", "South", "West")
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10}
_WEATHER_METRICS = (
    ("snow", ("snowfall_percentage", "snowfall_days", "total_snowfall")),
    ("freez", ("freezing_days",)),
    ("precip", ("precipitation_days", "total_precipitation")),
    ("rain", ("precipitation_days", "total_precipitation")),
)
_THRESHOLD = re.compile(
    r"\b(?P<op>more than|over|at least|fewer than|less than|under) (?P<n>\d+(?:\.\d+)?) "
    r"(?P<what>freezing|snow|snowfall|rain|rainy|precipitation) days\b"
)
_THRESHOLD_OPS = {
    "more than": "gt",
    "over": "gt",
    "at least": "gte",
    "fewer than": "lt",
    "less than": "lt",
    "under": "lt",
}
_THRESHOLD_METRICS = {
    "freezing": "freezing_days",
    "snow": "snowfall_days",
    "snowfall": "snowfall_days",
    "rain": "precipitation_days",
    "rainy": "precipitation_days",
    "precipitation": "precipitation_days",
}
_RANK_WORDS = ("most at risk", "highest-risk", "highest risk", "rank", "prioritiz", "prioritis", "exposed")
_VIEW = re.compile(
    r"\b(as an? (?P<type>table|bar chart|line chart|chart|cards?)|(?P<instead>table) instead"
    r"|(?:only )?the top (?P<n>\d+|one|two|three|four|five|ten))\b"
)


def _has_word(text: str, prefix: str) -> bool:
    return re.search(r"\b" + re.escape(prefix), text) is not None


def _call(tool: str, args: dict[str, object]) -> ToolCallPlan:
    return ToolCallPlan(tool=tool, args_json=json.dumps(args))


def _component(type_: str, evidence_id: str, **view: object) -> TableComponent:
    return TableComponent.model_validate({"type": type_, "evidence_id": evidence_id, **view})


def _answer(
    text: str,
    components: list[TableComponent],
    suggestions: list[str],
    *,
    premise: str | None = None,
    caveats: tuple[str, ...] = (),
) -> AgentAnswer:
    ids = list(dict.fromkeys(c.evidence_id for c in components))
    return AgentAnswer(
        answer=text,
        evidence_ids=ids,
        components=components[:4],
        caveats=[*caveats, SCRIPTED_CAVEAT][:5],
        premise_check=premise,
        suggestions=suggestions[:3],
    )


def _city(hub: HubRef) -> str:
    return hub.name.split(",")[0].strip()


def _mentioned_hubs(prompt: str, hubs: list[HubRef]) -> list[HubRef]:
    found: list[tuple[int, HubRef]] = []
    for hub in hubs:
        names = {hub.hub_id.replace("_", " "), _city(hub).lower(), _city(hub).lower().replace(".", "")}
        positions = [prompt.find(n) for n in names if n and prompt.find(n) >= 0]
        if positions:
            found.append((min(positions), hub))
    return [h for _, h in sorted(found, key=lambda t: t[0])]


def _results(turn_results: list[ToolResult]) -> list[ToolResult]:
    return [r for r in turn_results if r.result is not None and r.result.evidence_id]


def _latest(results: list[ToolResult], *, numeric: bool = True) -> ToolResult | None:
    for r in reversed(_results(results)):
        if not numeric or (r.result and r.result.columns):
            return r
    return None


# --------------------------------------------------------------------------- answers from evidence


def _ranking_answer(result: ToolResult) -> AgentAnswer:
    view = result.result
    assert view is not None and view.evidence_id is not None
    eid = view.evidence_id
    if not view.rows:
        return _answer(
            "No hub has a comparable value for this metric; the excluded hubs and their reasons are listed "
            "with the table.",
            [_component("table", eid)],
            STARTERS[1:],
        )
    label = view.columns[0].label.lower() if view.columns else "metric"
    top = view.rows[0]
    second = view.rows[1].hub_name if len(view.rows) > 1 else None
    city = top.hub_name.split(",")[0]
    text = f"**{top.hub_name}** ranks first on the {label}"
    text += f", followed by {second}." if second else "."
    dominant = view.context.for_hub(top.hub_id) if view.context else None
    if dominant:
        text += f" Its largest single contributor is {HAZARD_LABELS[dominant.hazard]}."
    text += (
        "\n\nThis is FEMA's long-term building-loss index (physical asset risk). It is not a probability of "
        "disruption or a forecast of company losses."
    )
    return _answer(
        text,
        [_component("bar_chart", eid), _component("table", eid)],
        [
            f"Why is {city} ranked first?",
            "Show only the top three as a bar chart",
            "Compare Miami and Houston",
        ],
    )


def _why_answer(hub: HubRef, result: ToolResult) -> AgentAnswer:
    view = result.result
    assert view is not None and view.evidence_id is not None
    eid = view.evidence_id
    if view.kind == "hub_breakdown":
        return _answer(
            f"The breakdown shows which hazards drive **{hub.name}**'s building-loss index; "
            "the longest bars are the main drivers.",
            [_component("breakdown", eid), _component("table", eid)],
            [f"Compare {_city(hub)} and Miami", "Which distribution hubs are most at risk?"],
        )
    dominant = view.context.for_hub(hub.hub_id) if view.context else None
    driver = (
        f"Its largest single contributor is **{HAZARD_LABELS[dominant.hazard]}** (share shown in the table)."
        if dominant
        else "The table shows its value."
    )
    rank = next((i for i, r in enumerate(view.rows) if r.hub_id == hub.hub_id), None)
    position = "ranks first" if rank == 0 else "is in the ranking"
    return _answer(
        f"**{hub.name}** {position} on the building-loss index. {driver} "
        "A per-hazard breakdown needs the hub analysis tool.",
        [_component("table", eid, hub_ids=[hub.hub_id])],
        [f"Compare {_city(hub)} and Miami", "Show this as a table instead"],
    )


def _comparison_answer(names: list[str], results: list[ToolResult]) -> AgentAnswer:
    components = [
        _component("bar_chart", r.result.evidence_id)
        for r in _results(results)
        if r.result and r.result.evidence_id
    ]
    if not components:
        return _no_result_answer()
    return _answer(
        f"Comparison of {' and '.join(names)}. Each chart uses one metric and one unit; physical "
        "asset risk and disruption exposure are never combined.",
        components,
        ["Show this as a table instead", "Which distribution hubs are most at risk?"],
    )


def _weather_answer(result: ToolResult) -> AgentAnswer:
    view = result.result
    assert view is not None and view.evidence_id is not None
    eid = view.evidence_id
    if view.kind == "time_series":
        return _answer(
            "The chart shows the yearly values. The changes are descriptive only, not an established trend.",
            [_component("line_chart", eid), _component("table", eid)],
            ["Show this as a table instead"],
        )
    hubs = ", ".join(dict.fromkeys(r.hub_name for r in view.rows))
    shown_2024 = any("2024" in c.label for c in view.columns)
    single = len(view.rows) * len(view.columns) <= 4
    return _answer(
        f"Modelled ERA5 weather for {hubs}; coverage is shown with each value.{_period_note(view)}",
        [_component("metric_cards", eid)]
        if single
        else [_component("bar_chart", eid), _component("table", eid)],
        [s for s in ("And in 2024?", "Show the last five years") if not shown_2024 or "2024" not in s],
    )


def _period_note(view: ResultView) -> str:
    """QA-12 / D33: state the effective period as computed (never "until today"), and the clipping."""
    column = next((c for c in view.columns if c.period is not None), None)
    if column is None or column.period is None:
        return ""
    note = f" Effective period: {column.period.start} to {column.period.end}"
    if column.requested_period is not None:
        note += (
            f" (requested to {column.requested_period.end}; ERA5 is published about 5 days late, so the most "
            "recent days may have no value yet)"
        )
    return note + "."


def _no_result_answer() -> AgentAnswer:
    return _answer(
        "The request could not be completed with the available tools, so no numbers are shown.",
        [],
        STARTERS,
    )


def _help_answer() -> AgentAnswer:
    return _answer(
        "I am the scripted demo analyst. I can rank hubs by FEMA building-loss risk, explain a hub's "
        "ranking, compare hubs by hazard and change how earlier results are shown."
        " Try one of the suggestions.",
        [],
        STARTERS,
    )


# --------------------------------------------------------------------------- planning


def _weather_metric(prompt: str, metric_ids: list[str]) -> str | None:
    for word, candidates in _WEATHER_METRICS:
        if _has_word(prompt, word):
            return next((m for m in candidates if m in metric_ids), None)
    return None


def _period(prompt: str) -> tuple[dict[str, object] | None, str | None]:
    """(PeriodSpec, group_by) per docs/architecture.md §5.2."""
    if re.search(r"last (five|5) years", prompt):
        return {"relative": "last_n_years", "n": 5}, "year"
    year = re.search(r"\b(19[4-9]\d|20\d\d)\b", prompt)
    if year:
        y = year.group(1)
        return {"start": f"{y}-01-01", "end": f"{y}-12-31"}, None
    if "last year" in prompt:
        return {"relative": "last_calendar_year"}, None
    if "this year" in prompt or "so far" in prompt or "year to date" in prompt:
        return {"relative": "year_to_date"}, None
    return None, None


def _weather_request(result: ToolResult) -> tuple[dict[str, object], object] | None:
    """(metric request, hub selector) of an earlier weather call (rank_hubs or compare_hubs), if any."""
    if result.result is None or result.tool not in ("rank_hubs", "compare_hubs"):
        return None
    args = json.loads(result.args_json)
    metric = args.get("metric") or next(iter(args.get("metrics") or []), None)
    if not isinstance(metric, dict) or "period" not in metric:
        return None
    return metric, args.get("hubs")


def _previous_weather(turn: ScriptTurn) -> tuple[dict[str, object], object] | None:
    return next((w for r in reversed(turn.earlier) if (w := _weather_request(r))), None)


def _is_weather_question(turn: ScriptTurn, prompt: str) -> bool:
    if any(_has_word(prompt, word) for word, _ in _WEATHER_METRICS):
        return True
    return _previous_weather(turn) is not None and _period(prompt)[0] is not None


def _weather_plan(turn: ScriptTurn, prompt: str, hubs: list[HubRef]) -> ToolCalls | AgentAnswer:
    """A weather metric over a period via rank_hubs (one value per hub); grouped history (line chart) via
    compare_hubs with group_by when that tool exists. Follow-ups ("And 2024?", "the last five years")
    reuse the previous weather request's metric and hubs with the new period."""
    metric_id = _weather_metric(prompt, turn.metric_ids)
    period, group_by = _period(prompt)
    previous = _previous_weather(turn)
    if metric_id is not None:
        metric: dict[str, object] = {"metric_id": metric_id}
        selector: object = {"hub_ids": [h.hub_id for h in hubs]} if hubs else None
    elif previous is not None and period is not None:
        metric, selector = previous
        if hubs:
            selector = {"hub_ids": [h.hub_id for h in hubs]}
    else:
        metric, selector = {}, None
    if not metric or "rank_hubs" not in turn.tools:
        return _answer(
            "Historical weather analysis is not available in this build yet, so no weather numbers are "
            "shown.",
            [],
            STARTERS[:2],
        )
    metric = {k: v for k, v in metric.items() if k != "period"}
    metric["period"] = period or {"relative": "last_calendar_year"}
    if group_by:
        if "compare_hubs" not in turn.tools:
            return _answer(
                "Grouping a weather metric by year (for a line chart) needs the comparison tool, which is "
                "not available in this build yet, so no yearly values are shown.",
                [],
                ["And in 2024?", "Which distribution hubs are most at risk?"],
            )
        args: dict[str, object] = {"metrics": [metric], "group_by": group_by}
        if selector:
            args["hubs"] = selector
        return ToolCalls(calls=[_call("compare_hubs", args)])
    args = {"metric": metric}
    if selector:
        args["hubs"] = selector
    return ToolCalls(calls=[_call("rank_hubs", args)])


def _threshold_call(turn: ScriptTurn, prompt: str) -> ToolCallPlan | None:
    """rank_hubs by the building-loss index over the hubs whose weather metric meets the threshold."""
    match = _THRESHOLD.search(prompt)
    metric_id = _THRESHOLD_METRICS[match.group("what")] if match else None
    if match is None or metric_id not in turn.metric_ids or "rank_hubs" not in turn.tools:
        return None
    period = _period(prompt)[0] or {"relative": "last_calendar_year"}
    flt = {
        "metric": {"metric_id": metric_id, "period": period},
        "op": _THRESHOLD_OPS[match.group("op")],
        "value": float(match.group("n")),
    }
    call = _ranking_call(prompt)
    args = json.loads(call.args_json)
    args["hubs"] = {**(args.get("hubs") or {}), "filters": [flt]}
    return _call("rank_hubs", args)


def _threshold_answer(result: ToolResult) -> AgentAnswer:
    answer = _ranking_answer(result)
    note = (
        "\n\nOnly hubs that meet the threshold are ranked; the others are listed under the table with the "
        "reason."
    )
    return answer.model_copy(update={"answer": answer.answer + note})


def _ranking_call(prompt: str) -> ToolCallPlan:
    metric: dict[str, object] = {"metric_id": "aggregate_building_loss_rate"}
    category = next((c for w, c in _CATEGORY_WORDS.items() if w in prompt), None)
    if category:
        metric["category"] = category.value
    args: dict[str, object] = {"metric": metric}
    region = next((r for r in _REGIONS if r.lower() in prompt), None)
    if region:
        args["hubs"] = {"region": region}
    return _call("rank_hubs", args)


def _view_change(turn: ScriptTurn, prompt: str) -> AgentAnswer | None:
    """Re-reference every numeric evidence item of the latest turn that produced one (no tool call)."""
    match = _VIEW.search(prompt)
    numeric = [r for r in _results(turn.earlier) if r.result and r.result.columns]
    if match is None or not numeric:
        return None
    last_run = numeric[-1].run
    group = {r.result.evidence_id: r.result.kind for r in numeric if r.run == last_run and r.result}
    requested = match.group("type") or match.group("instead")
    type_ = {
        "table": "table",
        "bar chart": "bar_chart",
        "line chart": "line_chart",
        "chart": "bar_chart",
    }.get(requested or "", "metric_cards" if requested and requested.startswith("card") else None)
    if type_ is None:
        type_ = "bar_chart" if "chart" in prompt else "table"
    view: dict[str, object] = {}
    n = match.group("n")
    if n:
        view["top_n"] = int(n) if n.isdigit() else _NUMBER_WORDS[n]
    components = [
        _component("bar_chart" if type_ == "line_chart" and kind != "time_series" else type_, eid, **view)
        for eid, kind in list(group.items())[:4]
        if eid
    ]
    shown = type_.replace("_", " ")
    return _answer(
        f"Here is the earlier result again as a {shown}; no new data was retrieved.",
        components,
        ["Show this as a table instead" if type_ != "table" else "Show this as a bar chart"],
    )


def _plan(turn: ScriptTurn) -> ScriptStep:
    prompt = turn.prompt.lower()
    hubs = _mentioned_hubs(prompt, turn.hubs)
    current = turn.current

    if "[scripted-fail]" in prompt:
        return ScriptedFailure(message="Scripted provider failure (test trigger).")
    if "[scripted-partial]" in prompt:
        if not current:
            return ToolCalls(
                calls=[_call("rank_hubs", {"metric": {"metric_id": "aggregate_building_loss_rate"}})]
            )
        return ScriptedFailure(message="Scripted provider failure after the first tool (test trigger).")

    view_change = _view_change(turn, prompt)
    if view_change is not None and not current:
        return view_change

    threshold = _threshold_call(turn, prompt)
    if threshold is not None:
        if not current:
            return ToolCalls(calls=[threshold])
        latest = _latest(current)
        return _threshold_answer(latest) if latest else _no_result_answer()

    if prompt.startswith("why") and hubs:
        hub = hubs[0]
        if "analyze_hub" in turn.tools:
            if not current:
                return ToolCalls(calls=[_call("analyze_hub", {"hub_id": hub.hub_id})])
            latest = _latest(current)
            return _why_answer(hub, latest) if latest else _no_result_answer()
        ranking = _latest(current) or next(
            (r for r in reversed(_results(turn.earlier)) if r.result and r.result.kind == "ranking"), None
        )
        if ranking is None:
            return ToolCalls(
                calls=[_call("rank_hubs", {"metric": {"metric_id": "aggregate_building_loss_rate"}})]
            )
        return _why_answer(hub, ranking)

    if _is_weather_question(turn, prompt):
        if not current:
            return _weather_plan(turn, prompt, hubs)
        latest = _latest(current)
        return _weather_answer(latest) if latest else _no_result_answer()

    if len(hubs) >= 2 and ("compare" in prompt or " vs" in prompt or " versus " in prompt):
        hub_ids = [h.hub_id for h in hubs]
        hazards = [h for w, codes in _HAZARD_WORDS.items() if w in prompt for h in codes]
        if current:
            return _comparison_answer([h.name for h in hubs], current)
        if "compare_hubs" in turn.tools:
            metrics = [{"metric_id": "building_loss_rate", "hazard": h.value} for h in hazards] or [
                {"metric_id": "aggregate_building_loss_rate"}
            ]
            return ToolCalls(
                calls=[_call("compare_hubs", {"hubs": {"hub_ids": hub_ids}, "metrics": metrics})]
            )
        metric_args = [{"metric_id": "building_loss_rate", "hazard": h.value} for h in hazards[:4]] or [
            {"metric_id": "aggregate_building_loss_rate"}
        ]
        return ToolCalls(
            calls=[_call("rank_hubs", {"metric": m, "hubs": {"hub_ids": hub_ids}}) for m in metric_args]
        )

    if any(word in prompt for word in _RANK_WORDS):
        if not current:
            return ToolCalls(calls=[_ranking_call(prompt)])
        latest = _latest(current)
        return _ranking_answer(latest) if latest else _no_result_answer()

    if "hub" in prompt and ("list" in prompt or "network" in prompt or "which hubs" in prompt):
        if not current:
            return ToolCalls(calls=[_call("get_hubs", {})])
        latest = _latest(current, numeric=False)
        if latest is None or latest.result is None or latest.result.evidence_id is None:
            return _no_result_answer()
        return _answer(
            "These are the active distribution hubs.",
            [_component("table", latest.result.evidence_id)],
            STARTERS[:2],
        )

    return _help_answer()


def next_step(turn: ScriptTurn) -> ScriptStep:
    """The scripted model's next response. After a rejected call it answers instead of retrying forever."""
    if turn.retries > 1 or (turn.retries and not _results(turn.current)):
        return _no_result_answer()
    step = _plan(turn)
    if isinstance(step, AgentAnswer):  # never suggest the question that was just asked
        asked = turn.prompt.strip().lower().rstrip("?.!")
        kept = [s for s in step.suggestions if s.strip().lower().rstrip("?.!") != asked]
        step = step.model_copy(update={"suggestions": kept})
    return step
