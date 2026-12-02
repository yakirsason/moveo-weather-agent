"""Outbound I/O package. Only modules in `app/sources/` may make HTTP calls (architecture boundary).

- http.py: shared client (timeout, bounded retries, semaphore, in-flight de-duplication, cache access)
- fema.py: FEMA National Risk Index counties
- (wave 2) openmeteo.py: historical weather; geocoding.py: hub location resolution
"""

from app.sources.http import SourceError, SourceHttp, Transport

__all__ = ["SourceError", "SourceHttp", "Transport"]
