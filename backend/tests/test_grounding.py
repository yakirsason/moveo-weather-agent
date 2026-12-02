"""D36 numerical grounding (pure): numbers and rank claims in answers must come from cited evidence."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app import engine, grounding
from app.contracts import MetricRequest
from app.engine import SourceData
from app.hubs import load_registry
from app.sources.fema import normalise
from tests.fema_fixture import attributes_by_fips

NOW = datetime(2026, 12, 2, tzinfo=UTC)
REG = load_registry()
HUBS = [REG.snapshot(h.hub_id) for h in REG.list_active()]
DATA = SourceData(fema={f: normalise(a) for f, a in attributes_by_fips().items()})


def ranking(metric: MetricRequest, limit: int | None = None):
    return engine.build_ranking(
        metric=metric, hubs=HUBS, data=DATA, order="desc", limit=limit, generated_at=NOW, sources=[]
    )


def frequency_comparison():
    requests = [MetricRequest(metric_id="hazard_frequency", hazard=h) for h in ("IFLD", "HAIL", "HWAV")]
    return engine.build_comparison(
        metric_requests=requests, hubs=HUBS, data=DATA, generated_at=NOW, sources=[]
    )


def breakdown(hub_id: str = "dallas"):
    return engine.build_hub_breakdown(
        hub=REG.snapshot(hub_id), peers=HUBS, data=DATA, generated_at=NOW, sources=[]
    )


def claims(text: str, *matrices, prompt: str = "") -> list[str]:
    allowed = grounding.allowed_from(list(matrices), extra_text=[prompt], extra_values=[8, 10, 5])
    return grounding.unsupported_claims(text, allowed)


AGG = MetricRequest(metric_id="aggregate_building_loss_rate")


@pytest.mark.parametrize(
    "text",
    [
        "Houston ranks first at 0.189 %/yr, then Miami (0.1637 %/yr) and St. Louis 0.14 %/yr.",
        "Houston leads with 0.1895%/yr; Detroit is last at 0.0749 %/yr (rank 8 of 8).",
        "Miami ranks #2 of 8 and St. Louis 3rd of 8.",
        "All 8 hubs were ranked; see E1. FEMA NRI v1.20 (December 2025), 2005-2024 record, as of 2026-12-02.",
        "1. Overview\n2. Drivers\n### 3. Caveats\nHouston is first.",
        "Miami is the second-highest hub.",
    ],
)
def test_grounded_text_passes(text):
    assert claims(text, ranking(AGG)) == []


@pytest.mark.parametrize(
    ("text", "bad"),
    [
        ("Houston is 1.16 times Miami.", "1.16"),  # a ratio the model computed
        ("Houston's index is 0.025 %/yr higher than Miami's.", "0.025"),  # a difference
        ("Detroit ranks 3rd of 8.", "3rd of 8"),  # Detroit is 8th
        ("Houston ranks fourth-highest.", "fourth"),
        ("The probability is 12%.", "12"),
    ],
)
def test_unsupported_numbers_and_ranks_are_named(text, bad):
    assert bad in " ".join(claims(text, ranking(AGG)))


def test_original_dallas_failure_rank_from_a_comparison_table_is_rejected():
    """Live M2 smoke: from a frequency comparison (no ranks), Gemini wrote 'Dallas ranks 3rd of 8 for inland
    flooding frequency'. Only the leader per column is computed in a comparison, so this is unsupported."""
    cmp = frequency_comparison()
    text = (
        "Dallas averages 4.6071 event-days/yr of inland flooding, 3rd of 8 hubs; Dallas is #1 for heat waves."
    )
    found = claims(text, cmp)
    assert found == ["3rd of 8"]  # the value 4.6071 is grounded; "#1" for heat waves is the computed leader
    # The same claim is grounded once a ranking that computes it is cited.
    ifld = ranking(MetricRequest(metric_id="hazard_frequency", hazard="IFLD"))
    assert claims(text, cmp, ifld) == []


def test_rank_claims_are_bound_to_the_hubs_named_in_the_sentence():
    m = breakdown("dallas")  # Dallas: index 5 of 8, tornado 1 of 8, hail 2 of 8
    assert claims("Dallas ranks 5th of 8 overall and 1st of 8 for tornado.", m) == []
    assert claims("Dallas ranks 4th of 8 overall.", m) == ["4th of 8"]  # no (4, 8) rank exists for Dallas
    shares = "Inland flooding is 59% of Dallas's index; hail 24%."
    assert claims(shares, m) == []


def test_counts_coverage_prompt_numbers_and_scaled_values_are_allowed():
    eal = ranking(MetricRequest(metric_id="building_expected_annual_loss", hazard="HRCN"), limit=2)
    hou = next(r for r in eal.rows if r.hub_id == "houston").cells[eal.columns[0].key].value
    text = f"Harris County's hurricane expected annual loss is about ${hou / 1e6:.1f}M; top 2 hubs shown."
    assert claims(text, eal) == []
    assert (
        claims("Hubs with more than 30 freezing days.", ranking(AGG), prompt="more than 30 freezing days")
        == []
    )
    assert claims("31 freezing days", ranking(AGG)) == ["31"]


# --------------------------------------------------------------------------- M4b: sentence splitting


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def test_st_louis_rank_claim_is_not_split_at_the_abbreviation():
    """Live QA (M4b): "… while St. Louis, MO ranks 2nd behind Dallas." was split after "St.", so the true
    St. Louis rank was checked against Dallas only and rejected (partial answer)."""
    m = ranking(MetricRequest(metric_id="building_loss_rate", hazard="TRND"))
    rank = {r.hub_id: r.rank for r in m.rows}
    first = next(r for r in m.rows if r.rank == 1)
    city = first.hub_name.split(",")[0]
    text = (
        f"{city} has the highest tornado building-loss rate, while St. Louis, MO ranks "
        f"{_ordinal(rank['st_louis'])} behind {city}."
    )
    allowed = grounding.allowed_from([m])
    exact = "Dallas has the highest tornado building-loss rate, while St. Louis, MO ranks 2nd behind Dallas."
    assert text == exact  # the live sentence (Dallas 1st, St. Louis 2nd in the fixture, as in E1 live)
    assert grounding.unsupported_claims(text, allowed) == []
    assert grounding.sentences(text, allowed) == [text]
    for variant in ("St. Louis is ranked 2 of 8.", "St. Louis, MO is #2 for tornadoes."):
        assert grounding.unsupported_claims(variant, allowed) == [], variant
    wrong = text.replace(_ordinal(rank["st_louis"]), _ordinal(rank["st_louis"] + 4))
    assert grounding.unsupported_claims(wrong, allowed) == [_ordinal(rank["st_louis"] + 4)]


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("Ft. Worth and Mt. Vernon are not hubs. Houston ranks 1st.", 2),
        ("The U.S. Census region is South, e.g. Houston. It ranks 1st.", 2),
        ("Houston vs. Miami: Houston ranks 1st.", 1),
    ],
)
def test_common_abbreviations_do_not_end_a_sentence(text, count):
    allowed = grounding.allowed_from([ranking(MetricRequest(metric_id="aggregate_building_loss_rate"))])
    assert grounding.unsupported_claims(text, allowed) == []
    assert len(grounding.sentences(text, allowed)) == count


def test_hub_name_with_a_period_keeps_its_sentence():
    """A hub added through hub management (M7) may carry a period that is not a common abbreviation."""
    allowed = grounding.Allowed(hub_names={"frt_smith": ["frt. smith, ar", "frt. smith", "frt smith"]})
    allowed.add_rank("frt_smith", 2, 9)
    allowed.add_rank("dallas", 1, 9)
    allowed.hub_names["dallas"] = ["dallas, tx", "dallas"]
    text = "Frt. Smith, AR ranks 2nd of 9, behind Dallas."
    assert grounding.sentences(text, allowed) == [text]
    assert grounding.unsupported_claims(text, allowed) == []


def test_denver_breakdown_rank_and_share_claims():
    """Live QA: "Compare Denver's snowfall days with its overall building-loss risk" was rejected with
    ['4th of 8', '50']. The rank is in the evidence (index_rank 4 of 8) and passes; '50' is not a displayed
    value (the inland-flooding share is 50.77 %, shown as 51 %), and the correction now names the closest
    evidence values so one repair suffices."""
    m = breakdown("denver")
    allowed = grounding.allowed_from([m])
    ok = (
        "Denver ranks 4th of 8 hubs on the building-loss index, just behind St. Louis, MO; inland flooding "
        "is 51% of it."
    )
    assert grounding.unsupported_claims(ok, allowed) == []
    rounded = "Denver ranks 4th of 8; about 50% of its index comes from inland flooding."
    claims = grounding.unsupported_claims(rounded, allowed)
    assert claims == ["50"]
    (hint,) = grounding.claim_hints(rounded, claims, allowed)
    assert "50.77" in hint


def test_rank_hint_lists_the_ranks_of_the_named_hub():
    m = breakdown("denver")
    allowed = grounding.allowed_from([m])
    text = "Denver ranks 2nd of 8 on the building-loss index."
    claims = grounding.unsupported_claims(text, allowed)
    assert claims == ["2nd of 8"]
    (hint,) = grounding.claim_hints(text, claims, allowed)
    assert "denver" in hint and "4 of 8" in hint


def test_d51_readable_period_dates_in_the_answer_are_grounded():
    """D51: a weather column for a partial period reads "Snow days — 1 Jan – 26 Nov 2026"; the answer may
    state that effective period in words (its day numbers come from the evidence), while its key stays
    machine stable ('snowfall_days:2026-01-01..2026-11-26')."""
    from datetime import date

    from app.contracts import PeriodRange, PeriodSpec

    period = PeriodRange(start=date(2026, 1, 1), end=date(2026, 11, 26))
    request = MetricRequest(metric_id="snowfall_days", period=PeriodSpec(start=period.start, end=period.end))
    column = engine.weather_column(request, period)
    assert column.key == "snowfall_days:2026-01-01..2026-11-26"
    assert column.label.endswith(" — 1 Jan – 26 Nov 2026")
    hubs = [load_registry().snapshot("denver")]
    matrix = engine.build_weather_ranking(
        metric=request,
        period=period,
        hubs=hubs,
        weather={},
        order="desc",
        limit=None,
        generated_at=datetime.now(UTC),
        sources=[],
    )
    allowed = grounding.allowed_from([matrix])
    for text in (
        "The data covers 1 January to 26 November 2026.",
        "The data covers 1 Jan – 26 Nov 2026.",
        "The data covers 1 Jan–26 Nov 2026 (330 of 330 days).",
        "The data covers January 1 to November 26, 2026.",
    ):
        assert grounding.unsupported_claims(text, allowed) == [], text
    # M8e: a day of the month inside a date is a date, not a quantitative claim, so it is not checked
    # against the evidence (it was before, only because the period's day numbers happened to be allowed).
    assert grounding.unsupported_claims("The data covers 1 January to 27 November 2026.", allowed) == []
    assert grounding.unsupported_claims("The data covers 1 Jan – 26 Nov 2026 (331 days).", allowed) == ["331"]


# --------------------------------------------------------------------------- M8e: dates written in words


E13_SENTENCE = (
    "Denver's snowfall for 1930 is not available: the Open-Meteo ERA5 archive starts on January 1, 1940, so "
    "the earliest year I can analyse is 1940."
)


def test_e13_availability_date_in_words_is_not_a_numeric_claim():
    """Live M8 flash-lite (E13, "How many snow days did Denver have in 1930?"): the answer stated the ERA5
    start as "January 1, 1940" with no evidence cited; ['1'] was rejected twice and the run failed."""
    from app import metrics

    prompt = "How many snow days did Denver have in 1930?"
    as_in_agent = grounding.allowed_from([], extra_text=[prompt, metrics.PERIOD_HELP])  # no evidence cited
    assert grounding.unsupported_claims(E13_SENTENCE, as_in_agent) == []
    assert grounding.unsupported_claims(E13_SENTENCE, grounding.Allowed()) == []
    assert grounding.unsupported_claims(E13_SENTENCE + " Denver had 12 snow days.", as_in_agent) == ["12"]


@pytest.mark.parametrize(
    "text",
    [
        "ERA5 data begins January 1, 1940.",
        "ERA5 data begins 1 Jan 1940.",
        "ERA5 data begins on Jan 1.",
        "ERA5 data begins on 1 January.",
        "ERA5 data begins on the 1st of January 1940.",
        "The period ends Dec 31, 2025.",
        "The period runs from Jan. 1, 1940 onwards.",
        "The period runs 1 Jan – 1 Dec 2026.",
        "The period runs 1 Jan–1 Dec 2026.",
        "The period runs January 1–15, 2026.",
        "The period runs 1–15 January 2026.",
        "The period runs from January 3 to February 28.",
        "January 12th was the coldest day.",
    ],
)
def test_day_of_month_inside_a_date_is_exempt(text):
    assert claims(text) == [], text


@pytest.mark.parametrize(
    ("text", "bad"),
    [
        ("Dallas ranks 1 of 9 in January.", "1 of 9"),  # 8 active hubs: no rank "of 9" exists
        ("Dallas ranks 1st of 9 hubs, 1 January 2026.", "1st of 9"),
        ("Dallas is 9th in March.", "9th"),
        ("January had 12 snow days.", "12"),
        ("In January 12 snow days were recorded.", "12"),
        ("There were 12 January storms.", "12"),
        ("On 1 January 2026, 1.5 % of the index was hail.", "1.5"),
        ("Between Jan 1 and Dec 31, 2025, Dallas had 17 snow days.", "17"),
    ],
)
def test_numbers_next_to_month_names_are_still_checked(text, bad):
    m = breakdown("dallas")
    assert bad in claims(text, m), text
