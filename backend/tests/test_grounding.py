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
