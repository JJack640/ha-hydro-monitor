"""Constants for the Rijkswaterstaat provider (Netherlands).

Rijkswaterstaat's "WaterWebservices" are JSON-over-POST services of the Dutch
ministry of infrastructure: a catalogue of locations and quantities, and the
online observations of those locations. Verified live on 2026-12-13: no key, no
gzip, data are public domain ("Publiek domein", data.overheid.nl), 95 % uptime
promised. The service moved once (the old host `waterwebservices.rijkswaterstaat.nl`
now redirects to a project page), so the contract check watches it.

* The catalogue (`OphalenCatalogus`) lists every location with the quantities it
  has, in surface water (compartment `OW`): water level `WATHTE` for 706
  locations (cm, relative to a datum: NAP, MSL or TAW) and discharge `Q` for 199
  (m³/s; nine more in m³/d, not offered). There is no groundwater here.
* `OphalenLaatsteWaarnemingen` gives the latest value of every combination a
  location ever had (many old ones): only about 310 water levels and 110
  discharges are younger than a day.
* `OphalenWaarnemingen` gives a series at 10-minute steps for a period (at most
  263,088 observations per request).

Only Rijkswaterstaat's own waters: the regional water authorities (waterschappen)
publish elsewhere. Documentation: https://rijkswaterstaatdata.nl/waterdata/
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from ...models import HydroMeasurementType

BASE_URL: Final = "https://ddapi20-waterwebservices.rijkswaterstaat.nl"
PATH_CATALOG: Final = "/METADATASERVICES/OphalenCatalogus"
PATH_LATEST: Final = "/ONLINEWAARNEMINGENSERVICES/OphalenLaatsteWaarnemingen"
PATH_SERIES: Final = "/ONLINEWAARNEMINGENSERVICES/OphalenWaarnemingen"

# Surface water.
COMPARTMENT: Final = "OW"

# Hydro Monitor measurement type -> the service's quantity (`Grootheid`) and the
# unit (`Eenheid`) asked for: a discharge in m³/d is another series.
QUANTITY_BY_TYPE: Final = {
    HydroMeasurementType.WATER_LEVEL: "WATHTE",
    HydroMeasurementType.DISCHARGE: "Q",
}
REQUEST_UNIT_BY_TYPE: Final = {
    HydroMeasurementType.WATER_LEVEL: "cm",
    HydroMeasurementType.DISCHARGE: "m3/s",
}
# The unit shown.
DISPLAY_UNIT_BY_TYPE: Final = {
    HydroMeasurementType.WATER_LEVEL: "cm",
    HydroMeasurementType.DISCHARGE: "m³/s",
}
TYPE_BY_QUANTITY: Final = {value: key for key, value in QUANTITY_BY_TYPE.items()}

# A location can have the same level against more than one datum (Maastricht:
# NAP 3914 cm, TAW 4147 cm). The first of these that has a current value is used
# and then kept, so the history never mixes two datums.
DATUM_PREFERENCE: Final = ("NAP", "MSL", "TAW")

# Values that are not measurements: `99999` stands for "no value", and the
# quality code 99 is "invalid". Anything outside these ranges is rejected too
# (a gauge relative to a datum reaches about 4700 cm on the Meuse, the Rhine's
# discharge about 13,000 m³/s).
INVALID_QUALITY_CODE: Final = "99"
VALUE_RANGE_BY_TYPE: Final = {
    HydroMeasurementType.WATER_LEVEL: (-2000.0, 9000.0),
    HydroMeasurementType.DISCHARGE: (-1000.0, 40000.0),
}

# A location is offered only while it delivers: a value of the last day.
MAX_AGE: Final = timedelta(hours=24)

UPDATE_INTERVAL: Final = timedelta(minutes=10)

# A request is cut off after 30 s (a 31-day series is 2.4 MB, the latest values
# of all water levels 3.6 MB) and tried up to twice more, waiting 2 and then 4
# seconds. An update has a 60 s budget (it may include the 31-day download), the
# catalog calls a 60 s budget.
REQUEST_TIMEOUT_SECONDS: Final = 30
REQUEST_RETRIES: Final = 2
RETRY_DELAY_SECONDS: Final = 2.0
UPDATE_BUDGET_SECONDS: Final = 60
CATALOG_BUDGET_SECONDS: Final = 60

# The own history: a new entry downloads this many days once; the series has a
# point every 10 minutes, thinned to one every 30 minutes except for the last
# hours (the 1-hour trend needs the 10-minute points).
HISTORY_DAYS: Final = 31
SEED_DAYS: Final = 31
RECENT_WINDOW: Final = timedelta(hours=3)
HISTORY_SPACING: Final = timedelta(minutes=30)

# Tide: a coastal or estuary gauge turns at least three times a day by a good
# deal more than any river or canal does; its trends mean nothing. The turns are
# counted in the last 24 hours, and only when at least 20 hours of them are known.
TIDE_WINDOW: Final = timedelta(hours=24)
TIDE_MIN_COVERAGE: Final = timedelta(hours=20)
TIDE_MIN_TURNS: Final = 3
TIDE_MIN_SWING_BY_TYPE: Final = {
    HydroMeasurementType.WATER_LEVEL: 20.0,  # cm
    HydroMeasurementType.DISCHARGE: 1.0,  # m³/s
}
# A swing also has to be this share of the range of the 24 hours.
TIDE_MIN_SWING_SHARE: Final = 0.3

LICENSE_NAME: Final = "Public domain"
INSTITUTION: Final = "Rijkswaterstaat"
SOURCE_URL: Final = "https://waterinfo.rws.nl"
