"""Hub Registry: active distribution hubs, region selection and immutable snapshots.

M1 backing store: `hubs.json` (8 hubs verified in Phase 1). M7 moves the backing store to SQLite
behind the same interface (docs/architecture.md §4.3).
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import TypeAdapter

from app.contracts import Hub, HubSnapshot, Region

HUBS_FILE = Path(__file__).with_name("hubs.json")


class UnknownHubError(KeyError):
    """Raised for a hub id that is not in the registry."""


class HubRegistry:
    def __init__(self, hubs: list[Hub]) -> None:
        ids = [h.hub_id for h in hubs]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate hub ids in registry")
        self._hubs = {h.hub_id: h for h in hubs}

    def list_active(self, region: Region | None = None) -> list[Hub]:
        hubs = [h for h in self._hubs.values() if h.status == "active"]
        if region is not None:
            hubs = [h for h in hubs if h.census_region == region]
        return sorted(hubs, key=lambda h: h.hub_id)

    def get(self, hub_id: str) -> Hub:
        try:
            return self._hubs[hub_id]
        except KeyError:
            raise UnknownHubError(hub_id) from None

    def snapshot(self, hub_id: str) -> HubSnapshot:
        h = self.get(hub_id)
        return HubSnapshot(
            hub_id=h.hub_id,
            revision=h.revision,
            name=h.name,
            lat=h.lat,
            lon=h.lon,
            county_fips=h.county_fips,
            county_name=h.county_name,
            state=h.state,
            census_region=h.census_region,
        )


def load_registry(path: Path = HUBS_FILE) -> HubRegistry:
    hubs = TypeAdapter(list[Hub]).validate_python(json.loads(path.read_text(encoding="utf-8")))
    return HubRegistry(hubs)
