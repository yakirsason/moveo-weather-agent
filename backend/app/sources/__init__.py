"""Outbound I/O package. Only modules in `app/sources/` may make HTTP calls (architecture boundary).

- http.py: shared client (timeout, bounded deadline-aware retries, semaphore, in-flight de-duplication,
  cache access, per-request telemetry)
- fema.py: FEMA National Risk Index counties
- geocoding.py: hub location resolution (Open-Meteo Geocoding, US Census Geocoder)
- (wave 2) openmeteo.py: historical weather
"""

from app.sources.http import Deadline, SourceError, SourceHttp, Transport, record_source_telemetry

__all__ = ["Deadline", "SourceError", "SourceHttp", "Transport", "record_source_telemetry"]
