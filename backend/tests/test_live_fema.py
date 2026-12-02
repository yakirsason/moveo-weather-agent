"""Live FEMA NRI check (free, no key). Run explicitly: pytest -m live tests/test_live_fema.py"""

from datetime import UTC, datetime

import pytest

from app import engine, store
from app.contracts import MetricRequest
from app.engine import SourceData
from app.hubs import load_registry
from app.sources import SourceHttp
from app.sources.fema import FEMA_EXPECTED_VERSION, FemaClient

GOLDEN = ["houston", "miami", "st_louis", "denver", "dallas", "chicago", "minneapolis", "detroit"]


@pytest.mark.live
@pytest.mark.anyio
async def test_live_fema_ranking_matches_golden(tmp_path):
    db = tmp_path / "live.db"
    store.init_db(db)
    registry = load_registry()
    hubs = [registry.snapshot(h.hub_id) for h in registry.list_active()]
    http = SourceHttp(db)
    records, source = await FemaClient(http).counties(h.county_fips for h in hubs)
    assert len(records) == 8 and source.dataset_version == FEMA_EXPECTED_VERSION
    m = engine.build_ranking(
        metric=MetricRequest(metric_id="aggregate_building_loss_rate"),
        hubs=hubs,
        data=SourceData(fema=records),
        order="desc",
        limit=None,
        generated_at=datetime.now(UTC),
        sources=[source],
    )
    assert [r.hub_id for r in m.rows] == GOLDEN
    assert http.attempts <= 3
