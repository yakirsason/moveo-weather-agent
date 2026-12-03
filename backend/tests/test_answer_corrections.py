"""D83 (M12k): answer corrections from the owner's hosted QA. FunctionModel / scripted only: no paid calls.

- D2: the Midwest winter starter carries an explicit, supported period (the last 3 winters, Dec-Feb, as
  explicit date ranges); the tools accept it and the columns read as winters, never as calendar years.
- D3: named storms and dated events the tools never report ("Hurricane Irma") are rejected with the single
  output repair, like ungrounded numbers; hazard names and title-case labels pass.
- D11: a premise check is shown once: an answer paragraph or caveat repeating it is dropped after validation.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo

from app import agent, grounding
from tests.test_agent_fema import Step, answer, call, scripted
from tests.test_conversation_reuse import env_factory, repairs  # noqa: F401  (pytest fixture)

WELCOME = Path(__file__).resolve().parents[2] / "frontend" / "src" / "views" / "WelcomeView.tsx"
WINTER_STARTER = "Analyze Midwest winter disruption over the last 3 winters (Dec–Feb)"
# Today is 2026-12-02 in the test app (TODAY_OVERRIDE): the last three complete winters.
WINTERS = [
    (date(2023, 12, 1), date(2024, 2, 29)),
    (date(2024, 12, 1), date(2025, 2, 28)),
    (date(2025, 12, 1), date(2026, 2, 28)),
]


def answer_with(text: str, ids: list[str], **fields: object) -> Step:
    def step(info: AgentInfo, msgs: list[ModelMessage]) -> ModelResponse:
        out = {"answer": text, "evidence_ids": ids, "components": [], **fields}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, out)])

    return step


# --------------------------------------------------------------------------- D2: winter starter


def test_d83_the_winter_starter_names_an_explicit_winter_period() -> None:
    """The welcome screen sends this exact text; it states the period (no clarification needed) and says
    which months a winter is."""
    assert f"'{WINTER_STARTER}'" in WELCOME.read_text(encoding="utf-8")
    assert "Analyze winter disruption across the Midwest'" not in WELCOME.read_text(encoding="utf-8")


def test_d83_season_rule_maps_winters_to_date_ranges_never_calendar_years() -> None:
    rules = " ".join(agent.SYSTEM_RULES.split())
    season = 'a season ("last winter", "the last 3 winters") = dates per season (Dec-Feb), one metric each'
    assert season in rules
    assert "never present calendar-year values as a season" in rules


def test_d83_winter_starter_runs_on_three_explicit_winters_without_clarification(env_factory) -> None:  # noqa: F811
    seen: list[ModelMessage] = []
    metrics = [
        {"metric_id": "snowfall_days", "period": {"start": s.isoformat(), "end": e.isoformat()}}
        for s, e in WINTERS
    ]
    args = {"hubs": {"region": "Midwest"}, "metrics": metrics}
    text = "Minneapolis had the most snow days in each of the last three winters (modelled ERA5 history)."
    script = {
        WINTER_STARTER: [
            call("compare_hubs", args),
            answer(text, ["E1"], [{"type": "table", "evidence_id": "E1"}]),
        ]
    }
    env = env_factory(scripted(script, seen))
    cid = env.new()
    view = env.ask(cid, WINTER_STARTER)
    assert view["status"] == "complete", view.get("error")
    assert repairs(view) == []
    instructions = next(m.instructions for m in seen if isinstance(m, ModelRequest) and m.instructions)
    assert "Today's date: 2026-12-02" in instructions  # the model can place "the last 3 winters"
    matrix = env.evidence(cid, "E1")
    assert {h.hub_id for h in matrix.hub_snapshots} == {"chicago", "detroit", "minneapolis", "st_louis"}
    periods = [(c.period.start, c.period.end) for c in matrix.columns if c.period]
    assert periods == WINTERS  # each column is one Dec-Feb winter, none is a calendar year
    assert all(c.requested_period is None for c in matrix.columns)  # nothing clipped
    assert all(r.cells[c.key].value is not None for r in matrix.rows for c in matrix.columns)


# --------------------------------------------------------------------------- D3: named storms and events


@pytest.mark.parametrize(
    ("text", "flagged"),
    [
        ("Miami ranks first, driven by Hurricane Irma in 2017.", ["Hurricane Irma"]),
        ("Houston's flooding reflects Hurricane Harvey's rainfall.", ["Hurricane Harvey"]),
        ("Tropical Storm Allison flooded Houston.", ["Tropical Storm Allison"]),
        ("Winter Storm Uri drove the Dallas freezing days.", ["Winter Storm Uri"]),
        ("Superstorm Sandy shows the coastal exposure.", ["Superstorm Sandy"]),
        ("hurricanes Katrina and Rita", ["hurricanes Katrina"]),
        ("Dallas stands out after the 2021 Texas freeze.", ["the 2021 Texas freeze"]),
        ("The 2020 derecho explains Chicago's wind values.", ["The 2020 derecho"]),
    ],
)
def test_d83_named_storms_and_dated_events_are_flagged(text: str, flagged: list[str]) -> None:
    assert grounding.named_events(text) == flagged


@pytest.mark.parametrize(
    "text",
    [
        "Hurricane is the dominant hazard for Miami.",
        "Hurricane, Inland Flooding and Coastal Flooding drive the index.",
        "Hurricane Loss per $1M is highest in Houston.",
        "Severe Storm Frequency is highest in Denver; Ice Storm and Winter Weather follow.",
        "Ice Storm Index values are small. Winter Storm Exposure is not a FEMA hazard name.",
        "### Severe Storm Drivers\nHail dominates.",
        "Snow days in the 2025 calendar year; the 2023 winter had fewer.",
        "Storm frequency is a modelled long-run average.",
        "The 2024 snow days and the 2021-2025 freeze counts.",
    ],
)
def test_d83_hazard_names_and_labels_are_not_named_events(text: str) -> None:
    assert grounding.named_events(text) == []


def test_d83_events_the_user_or_the_evidence_names_may_be_mentioned() -> None:
    text = "The tools don't report individual storms such as Hurricane Harvey."
    assert grounding.named_events(text, "Was Houston's risk driven by Hurricane Harvey?") == []
    assert grounding.named_events(text, "Why is Houston's risk high?") == ["Hurricane Harvey"]


def test_d83_unsupported_storm_attribution_is_repaired_once(env_factory) -> None:  # noqa: F811
    q = "Why does Miami rank high?"
    wrong = "Miami ranks high on hurricane loss, a result of Hurricane Irma."
    right = "Miami ranks high on hurricane loss: Hurricane is its dominant hazard."
    script: dict[str, list[Step]] = {
        q: [
            call("analyze_hub", {"hub_id": "miami"}),
            answer(wrong, ["E1"]),
            answer(right, ["E1"]),
        ]
    }
    env = env_factory(scripted(script))
    view = env.ask(env.new(), q)
    assert view["status"] == "complete" and view["answer_markdown"] == right
    (repair,) = repairs(view)
    assert "Hurricane Irma" in repair and "never individual storms" in repair


def test_d83_a_storm_the_user_asked_about_needs_no_repair(env_factory) -> None:  # noqa: F811
    q = "Did Hurricane Irma make Miami the riskiest hub?"
    text = "The tools don't report individual storms such as Hurricane Irma; Hurricane dominates Miami."
    script: dict[str, list[Step]] = {q: [call("analyze_hub", {"hub_id": "miami"}), answer(text, ["E1"])]}
    env = env_factory(scripted(script))
    view = env.ask(env.new(), q)
    assert view["status"] == "complete" and view["answer_markdown"] == text
    assert repairs(view) == []


# --------------------------------------------------------------------------- D11: premise shown once

PREMISE = "Not quite: Dallas is not the hub most exposed to severe storms; Denver has the higher index."


@pytest.mark.parametrize(
    "lead",
    [
        PREMISE,
        "Not quite. Dallas is not the hub most exposed to severe storms: Denver has the higher index.",
        "**Premise check:** the data does not support that Dallas is the most exposed hub.",
        "Premise: Dallas is not the most exposed hub.",
    ],
)
def test_d83_an_answer_paragraph_repeating_the_premise_is_dropped(lead: str) -> None:
    body = "Hail drives Dallas's Severe Storm loss.\n\nWatch Denver and Dallas."
    assert grounding.without_repeated_premise(f"{lead}\n\n{body}", PREMISE) == body
    assert grounding.without_repeated_premise(body, PREMISE) == body  # idempotent


@pytest.mark.parametrize(
    ("text", "premise"),
    [
        ("Denver leads the Severe Storm index; Dallas follows.\n\nHail drives both.", PREMISE),  # paraphrase
        (PREMISE, PREMISE),  # the only paragraph: the answer is never emptied
        (f"{PREMISE}\n\nHail drives both.", None),  # no premise check
        (f"Hail drives both.\n\n{PREMISE}", PREMISE),  # only the first paragraph is considered
    ],
)
def test_d83_other_answers_are_left_untouched(text: str, premise: str | None) -> None:
    assert grounding.without_repeated_premise(text, premise) == text


def test_d83_a_repeated_premise_is_stored_once(env_factory) -> None:  # noqa: F811
    q = "Is Dallas the most exposed hub to severe storms?"
    body = "Denver leads; hail drives Dallas's Severe Storm loss."
    script: dict[str, list[Step]] = {
        q: [
            call("analyze_hub", {"hub_id": "dallas"}),
            answer_with(
                f"{PREMISE}\n\n{body}",
                ["E1"],
                premise_check=PREMISE,
                caveats=[PREMISE, "FEMA values are long-run estimates."],
            ),
        ]
    }
    env = env_factory(scripted(script))
    view = env.ask(env.new(), q)
    assert view["status"] == "complete"
    assert view["premise_check"] == PREMISE
    assert view["answer_markdown"] == body
    assert view["caveats"] == ["FEMA values are long-run estimates."]
    assert repairs(view) == []
