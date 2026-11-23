"""Constants for the Hub'Eau provider (France, hydrometry and groundwater).

Hub'Eau is the open API platform of the French water information system
(SIE), run by the OFB. Verified live on 2026-11-22: no key, gzip, data under
the Licence Ouverte Etalab (free incl. commercial use, the author must be
cited), raw "quasi real time" data. The terms of use ask for filters (area,
time, fields) and compression, which this provider does.

* Hydrometry v2 (`/api/v2/hydrometrie`): water level H (mm) and discharge Q
  (l/s) of about 4200 stations in service, updated every 5 minutes from the
  PHyC platform of the Service Central Vigicrues (ex-SCHAPI), history one
  month.
* Piezometry v1 (`/api/v1/niveaux_nappes`): groundwater levels from the ADES
  portal, hourly for about 2000 real-time stations, integrated daily.

Documentation: https://hubeau.eaufrance.fr/page/api-hydrometrie
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from ...models import HydroMeasurementType

BASE_URL: Final = "https://hubeau.eaufrance.fr/api/v2/hydrometrie"
PIEZOMETRY_BASE_URL: Final = "https://hubeau.eaufrance.fr/api/v1/niveaux_nappes"

STATIONS_ENDPOINT: Final = "referentiel/stations"
OBSERVATIONS_ENDPOINT: Final = "observations_tr"

# Hydro Monitor measurement type -> Hub'Eau `grandeur_hydro`.
HYDRO_TO_HUBEAU_GRANDEUR: Final = {
    HydroMeasurementType.WATER_LEVEL: "H",
    HydroMeasurementType.DISCHARGE: "Q",
}

# Hub'Eau delivers millimetres and litres per second; the other providers
# show centimetres and cubic metres per second, so the values are converted
# (exactly, by dividing) when they are mapped.
HUBEAU_DIVISOR: Final = {
    HydroMeasurementType.WATER_LEVEL: 10,
    HydroMeasurementType.DISCHARGE: 1000,
}
HUBEAU_UNIT: Final = {
    HydroMeasurementType.WATER_LEVEL: "cm",
    HydroMeasurementType.DISCHARGE: "m³/s",
}

# Stations listed for discovery: only what the mapper reads.
STATION_FIELDS: Final = (
    "code_station",
    "code_site",
    "libelle_station",
    "libelle_cours_eau",
    "libelle_commune",
    "code_departement",
    "latitude_station",
    "longitude_station",
)

# A station that reported within this window counts as delivering data. The
# station list does not say whether a station has H and/or Q, and several
# stations (about one in six) report nothing at all.
PROBE_WINDOW: Final = timedelta(hours=3)

# Nearby stations are listed within this radius with ONE request (an empty
# answer ends the search at once, which is the case for every user far from
# France); the nearest ones are then checked for data, 100 at a time.
MAX_SEARCH_RADIUS_KM: Final = 200

# The API refuses a start older than one month with HTTP 400 (31 days fails
# today). 27 days stay valid in a 28-day February too, and cover the 7-day
# trend; the "30-day" low and high of a Hub'Eau entry therefore span up to 27
# days.
HISTORY_DAYS: Final = 27
HISTORY_TIMESTEP_MINUTES: Final = 60
HISTORY_REFRESH: Final = timedelta(hours=6)

# The national list of stations in service is cached in Home Assistant's
# storage; the catalog class applies the shared CATALOG_CACHE_HOURS.
MAX_CODES_PER_REQUEST: Final = 100  # URL length limit 2083 characters

UPDATE_INTERVAL: Final = timedelta(minutes=30)

# Time budget of one catalog call. The setup dialog waits for every provider,
# and a hanging Hub'Eau request takes up to 61 s (30 s timeout, one retry) even
# for a user in Germany who gets no French station at all. When the budget is
# used up, Hub'Eau counts as unavailable and the other providers fill the list.
NEARBY_BUDGET_SECONDS: Final = 20
SEARCH_BUDGET_SECONDS: Final = 45  # includes the first download of the list

# Hub'Eau sometimes lets a request hang (about one in five to ten), so the
# timeout is short and a failed request is tried once more.
REQUEST_TIMEOUT_SECONDS: Final = 30
REQUEST_RETRIES: Final = 1
RETRY_DELAY_SECONDS: Final = 1.0

LICENSE_NAME: Final = "Licence Ouverte (Etalab)"

# The author to cite (Licence Ouverte): the producer of the data, with Hub'Eau
# as the distributor. Shown as the device manufacturer.
INSTITUTION_HYDRO: Final = "Hub'Eau · PHyC / Service Central Vigicrues"
INSTITUTION_GROUNDWATER: Final = "Hub'Eau · ADES (BRGM)"

STATION_PAGE_URL: Final = "https://hydro.eaufrance.fr/stationhydro/{code_station}/fiche"
