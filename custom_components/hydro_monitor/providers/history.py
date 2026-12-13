"""A station's own history of readings, for providers that only publish the latest.

Some services give the current value and nothing else (Austria's OGC API). To
offer the same trends and 30-day extremes as the other providers, such a
provider keeps what it has seen: every new reading is added here and the whole
series is handed to `series.observation_from_series`. The points are kept in
Home Assistant's storage, so a restart does not start over.

The history is only as long as the entry has been running: the 1-day trend needs
about two days of readings, the 7-day trend about eight, and the 30-day extremes
grow to 30 days. A gap (Home Assistant switched off) stays a gap.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.helpers.storage import Store

# How long after a change the points are written to storage (changes arrive
# every few minutes at most; one write per update is plenty).
_SAVE_DELAY_SECONDS = 60


class ObservationHistory:
    """The (time, value) points of one station, kept for a number of days."""

    def __init__(self, store: Store[dict[str, Any]] | None, days: int) -> None:
        """Initialize an empty history; `store` None keeps it in memory only."""
        self._store = store
        self._keep = timedelta(days=days)
        self._points: dict[datetime, float] = {}
        self._loaded = False

    async def async_load(self) -> None:
        """Read the stored points once per instance."""
        if self._loaded or self._store is None:
            self._loaded = True

            return

        self._loaded = True
        stored = await self._store.async_load()
        raw = stored.get("points") if isinstance(stored, dict) else None

        if not isinstance(raw, list):
            return

        for item in raw:
            try:
                seconds, value = item
                self._points[datetime.fromtimestamp(float(seconds), UTC)] = float(value)
            except (TypeError, ValueError, OverflowError, OSError):
                continue

        self._prune()

    def add(self, timestamp: datetime, value: float) -> bool:
        """Remember a reading; return whether it was new.

        A reading with a timestamp that is already known (the service shows the
        same value until it has a new one) is ignored.
        """
        if timestamp in self._points:
            return False

        self._points[timestamp] = value
        self._prune()

        if self._store is not None:
            self._store.async_delay_save(self._data_to_save, _SAVE_DELAY_SECONDS)

        return True

    def points(self) -> list[tuple[datetime, float]]:
        """Return the points, oldest first."""
        return sorted(self._points.items())

    def _prune(self) -> None:
        """Drop points older than the kept window (measured from the newest)."""
        if not self._points:
            return

        limit = max(self._points) - self._keep

        for timestamp in [key for key in self._points if key < limit]:
            del self._points[timestamp]

    def _data_to_save(self) -> dict[str, Any]:
        """Return the storage form: [epoch seconds, value] pairs."""
        return {
            "points": [
                [timestamp.timestamp(), value] for timestamp, value in self.points()
            ]
        }
