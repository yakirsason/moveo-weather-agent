"""M12c answer quality (D75): the analyst instructions ask for a concise, decision-oriented answer (direct
answer first, components carry the data, two to four insights, follow-ups in suggestions), displayed
precision only, limitations only in caveats, no positional words, and FEMA long-run frequency labelled apart
from ERA5 history. The rules stay general (no case ids, golden values or hub names in the new rules) and
no longer than before. [D83] Insights name hubs to watch, never mitigation unless asked; a request for a brief
answer gets one to three sentences without headings. Phrases are compared with whitespace collapsed, so a
rewrap of the rules is not a failure. FunctionModel only: no paid model calls."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from pydantic_ai.messages import ModelMessage, ModelRequest

from app import agent, grounding
from app.hubs import load_registry
from tests.test_agent_fema import answer, scripted
from tests.test_conversation_reuse import Env

RULES = agent.SYSTEM_RULES
CASES_FILE = Path(__file__).resolve().parents[1] / "evals" / "product_cases.json"
SIZE_BEFORE_D75 = 10_446  # characters of SYSTEM_RULES on main @ 158195c

ANSWER_QUALITY_PRINCIPLES = (
    # shape: direct answer first, then components, then insights, then follow-ups
    "concise and decision-oriented",
    "Lead with the direct answer in one or two sentences, as its own first paragraph",
    "Then let components carry the data",
    "Never restate them in prose: no row-by-row\n  walk-through",
    "Then two or three short insights the components don't state",
    # [M12d] drivers only from evidence; recommendations only when asked; headings only for multi-part
    "Drivers come only from evidence",
    "as few as answer the question: usually one, at\n  most two",
    "show a hub breakdown only when the question is about that hub",
    "never explain values with weather\n  mechanisms or events the tools don't report",
    "recommend actions only when asked what to do",
    "short headed sections only for a multi-part question",
    "what it means for a logistics decision",
    # [D83] no mitigation unless asked; brief answers stay brief
    "(which hubs to watch or assess; no mitigation unless asked)",
    "asked for a brief answer, give one to three sentences, no headings",
    "Answer every part of the question",
    "follow-up questions in suggestions, not in the answer",
    # repetition
    "Limitations go only in caveats",
    "never in a caveats\n  or limitations section of the answer",
    "When premise_check is set, don't repeat it in the answer",
    # positional slips
    'never by position ("below", "above",\n  "following")',
    # precision
    "Quote values exactly as displayed, never with more decimals than the components show",
    "shares are whole\n  percentages",
    # FEMA long-run frequency vs ERA5 history
    "a modelled long-run average",
    "ERA5 weather history for a specific period",
    "label each in a short phrase",
    "never compare their numbers as if they measured the same thing",
)

PRESERVED = (  # completeness, grounding, premise checks, two dimensions, I1-I5 (D69)
    "every hub the answer to the user's question hinges on",
    "Get every number from the tools",
    "call rank_hubs only\n  when no evidence holds the rank",
    "Never call a tool again with the same arguments",
    "premise_check is\n  required",
    "Two dimensions, never merged into one score",
    "cross-check the other dimension briefly",
    "also report\n  each hazard's own value",
    "or supports it only in part",
    "Proactive analysis stays welcome",
    "Every weather analysis needs a period",
    "List the facility-specific information needed before investing",
    "Keep FEMA 'Not Applicable'",
)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _section(title: str) -> str:
    start = RULES.index(title)
    end = re.search(r"\n[A-Z][^\n]*:\n", RULES[start + len(title) :])
    return RULES[start : start + len(title) + (end.start() if end else len(RULES))]


def _golden_values() -> list[float]:
    values: list[float] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("value", "min", "max") and isinstance(value, int | float):
                    values.append(float(value))
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(json.loads(CASES_FILE.read_text(encoding="utf-8")))
    return values


def test_d75_instructions_reach_the_model_with_the_answer_quality_principles(tmp_path: Path) -> None:
    seen: list[ModelMessage] = []
    env = Env(tmp_path, scripted({"q": [answer("The hubs differ.", [])]}, seen))
    try:
        env.ask(env.new(), "q")
    finally:
        env.close()
    instructions = next(m.instructions for m in seen if isinstance(m, ModelRequest) and m.instructions)
    instructions = _flat(instructions)
    for phrase in ANSWER_QUALITY_PRINCIPLES:
        assert _flat(phrase) in instructions, phrase


def test_d75_existing_rules_are_preserved() -> None:
    for phrase in PRESERVED:
        assert _flat(phrase) in _flat(RULES), phrase


def test_d75_overlapping_rules_were_merged_not_appended() -> None:
    """The replaced rules are gone and the instructions grew by at most 8% (targeted edits: D75, plus the
    owner-approved M12d rules on evidence-only drivers and answer length)."""
    for removed in (
        "Do not repeat full tables in text",
        "Answer length adapts to the question",
        "At most one extra relevant check",
        "then the components, then the explanation",
        "which hubs to watch, assess or plan around",  # [D83] invited mitigation advice
    ):
        assert removed not in RULES, removed
    assert RULES.count("Limitations go only in caveats") == 1
    assert RULES.count("don't repeat it in the answer") == 1
    assert len(RULES) <= SIZE_BEFORE_D75 * 1.08, len(RULES)


def test_d75_instructions_contain_no_eval_specific_content() -> None:
    """No eval case ids, no golden value at any display rounding (years and single digits aside), and no
    hub names in the answer-shape and numbers rules (their examples use placeholders)."""
    assert not re.search(r"\bE\d{2}\b", RULES)
    goldens = _golden_values()
    assert goldens, "no golden values found in the eval cases"
    for match in grounding.NUMBER_RE.finditer(RULES):
        token = match.group(1).replace(",", "") + (match.group(2) or "")
        number = float(token)
        decimals = len(match.group(2) or "") - 1 if match.group(2) else 0
        if number < 10 or (number.is_integer() and 1900 <= number <= 2100):
            continue
        tolerance = 0.5 * 10 ** (-max(decimals, 0))
        hits = [g for g in goldens if math.isclose(g, number, abs_tol=tolerance)]
        assert not hits, (token, hits)
    names = {h.name.lower() for h in load_registry().list_all()}
    for title in ("Answer shape", "Numbers and evidence:"):
        section = _section(title).lower()
        assert not [n for n in names if n in section], title
