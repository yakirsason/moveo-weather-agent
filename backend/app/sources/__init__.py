"""Outbound I/O package. Only modules in `app/sources/` may make HTTP calls (architecture boundary).

- http.py: shared client (timeout, bounded retries, semaphore, in-flight de-duplication, cache access)
- fema.py: FEMA National Risk Index counties
- geocoding.py: hub location resolution (Open-Meteo Geocoding, US Census Geocoder)
- (wave 2) openmeteo.py: historical weather
"""

from app.sources.http import SourceError, SourceHttp, Transport

__all__ = ["SourceError", "SourceHttp", "Transport"]
