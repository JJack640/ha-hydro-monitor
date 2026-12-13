"""Constants for the eHYD provider (Austria, BMLUK).

The "Downloaddienst Hydrographie Österreich" of the Austrian Federal Ministry
(BMLUK) is an OGC API Features service (GeoServer) with the current readings of
the hydrographic services of the federal states. Verified live on 2026-12-10: no
key, gzip, about 0.2 s, data under CC BY 4.0 (the publisher names no attribution
wording). It only holds the current value of each station, no history, so the
provider collects its own (see `providers/history.py`).

* `pegel_aktuell`: 300 gauges, one quantity each (Q in m³/s, W in cm or, for
  lakes, in m ü.A); the whole country is about 17 KB compressed.
* `grundwasser_aktuell`: 232 groundwater stations, level in m ü.A, one value a
  day, about 14 KB compressed.

Documentation: https://data.gv.at (dataset "Aktuelle Pegelstände Österreich").
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from ...models import HydroMeasurementType

BASE_URL: Final = "https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1"

# Collection ids carry the service's prefix.
COLLECTION_SURFACE: Final = "i000501:pegel_aktuell"
COLLECTION_GROUNDWATER: Final = "i000501:grundwasser_aktuell"

# Hydro Monitor measurement type -> collection. A station delivers exactly one
# quantity, so the collection and the `parameter` of a row tell its type.
COLLECTION_BY_TYPE: Final = {
    HydroMeasurementType.DISCHARGE: COLLECTION_SURFACE,
    HydroMeasurementType.WATER_LEVEL: COLLECTION_SURFACE,
    HydroMeasurementType.GROUNDWATER_LEVEL: COLLECTION_GROUNDWATER,
}
# `parameter` of a surface water row.
PARAMETER_BY_TYPE: Final = {
    HydroMeasurementType.DISCHARGE: "Q",
    HydroMeasurementType.WATER_LEVEL: "W",
}
TYPE_BY_PARAMETER: Final = {value: key for key, value in PARAMETER_BY_TYPE.items()}

# Groundwater rows carry no unit; the levels are metres above sea level.
GROUNDWATER_UNIT: Final = "m ü.A"

# A station is offered only while it delivers: a surface water value of the last
# day, a groundwater value of the last week (the stations transmit once a day, and
# a few fall silent for weeks: the service marks those with `transp`).
SURFACE_MAX_AGE: Final = timedelta(hours=24)
GROUNDWATER_MAX_AGE: Final = timedelta(days=7)

UPDATE_INTERVAL: Final = timedelta(minutes=30)

# The same lessons as Hub'Eau: a request is cut off after 15 s and tried up to
# twice more, waiting 2 and then 4 seconds; an update has a 40 s budget.
REQUEST_TIMEOUT_SECONDS: Final = 15
REQUEST_RETRIES: Final = 2
RETRY_DELAY_SECONDS: Final = 2.0
UPDATE_BUDGET_SECONDS: Final = 40
CATALOG_BUDGET_SECONDS: Final = 30

# A station's readings are kept this long (a 30-day window and a margin).
HISTORY_DAYS: Final = 31

LICENSE_NAME: Final = "CC BY 4.0"
# The author to cite (CC BY): the ministry as publisher and the state service the
# reading comes from. Shown as the device manufacturer.
INSTITUTION: Final = "BMLUK"
INSTITUTION_FALLBACK_SERVICE: Final = "Hydrographische Landesdienste"
