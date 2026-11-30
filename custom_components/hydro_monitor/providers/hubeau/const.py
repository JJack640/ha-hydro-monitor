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

PIEZOMETRY_STATIONS_ENDPOINT: Final = "stations"
PIEZOMETRY_SERIES_ENDPOINT: Final = "chroniques_tr"

# Every measurement type Hub'Eau serves: the two hydrometry quantities and the
# groundwater level.
HUBEAU_MEASUREMENT_TYPES: Final = frozenset(
    {
        HydroMeasurementType.WATER_LEVEL,
        HydroMeasurementType.DISCHARGE,
        HydroMeasurementType.GROUNDWATER_LEVEL,
    }
)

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

# Groundwater stations (piezometry): the station list has `date_fin_mesure`,
# but that includes stations ADES only updates every few days, which have no
# real-time series. The real-time series itself tells which stations deliver:
# one request for the area, rows of the last day, one row per station and hour.
# 24 hours because some stations report with a delay of half a day.
GROUNDWATER_PROBE_WINDOW: Final = timedelta(hours=24)
GROUNDWATER_STATION_FIELDS: Final = (
    "code_bss",
    "libelle_pe",
    "nom_commune",
    "x",
    "y",
    "altitude_station",
    "noms_masse_eau_edl",
    "codes_masse_eau_edl",
)
# The real-time groundwater stations of the whole country, for the name search.
# The API refuses to page past 20000 rows, and a day of every station is about
# 40000 rows, so metropolitan France (incl. Corsica) is asked in 24 boxes
# (min longitude, min latitude, max longitude, max latitude) of at most ~7000
# rows each; a box that still overflows is split further.
_FRANCE_LONGITUDES: Final = (-5.5, -2.9, -0.3, 2.3, 4.9, 7.5, 10.0)
_FRANCE_LATITUDES: Final = (41.0, 43.6, 46.2, 48.8, 51.5)
FRANCE_TILES: Final = tuple(
    (
        _FRANCE_LONGITUDES[i],
        _FRANCE_LATITUDES[j],
        _FRANCE_LONGITUDES[i + 1],
        _FRANCE_LATITUDES[j + 1],
    )
    for i in range(len(_FRANCE_LONGITUDES) - 1)
    for j in range(len(_FRANCE_LATITUDES) - 1)
)
MAX_PARALLEL_REQUESTS: Final = 4
MAX_TILE_SPLITS: Final = 3

# Hourly values: 800 rows are about 33 days, which covers the 7-day trend and
# a 27-day extreme like the hydrometry entries.
GROUNDWATER_SERIES_ROWS: Final = 800
GROUNDWATER_UNIT: Final = "m NGF"
GROUNDWATER_DEPTH_UNIT: Final = "m"
# A station code is up to ~16 characters: 100 per request keep the URL below its
# 2083 character limit (checked live with 120).
MAX_GROUNDWATER_CODES_PER_REQUEST: Final = 100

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

# Each update asks for everything of the last hours at the stations' own pace
# (10 to 15 minutes): the newest row is the value, the rows of the last hour give
# the 1-hour trend. 6 hours also cover a station that publishes hourly.
RECENT_HOURS: Final = 6
RECENT_ROWS: Final = 200

# The reference statistics come from the daily values of `obs_elab` (the API
# keeps the fine-grained series for one month only). One request of ~11 000 rows
# for 30 years; downloaded in the background, kept in storage, refreshed monthly.
OBSERVATIONS_DAILY_ENDPOINT: Final = "obs_elab"
REFERENCE_YEARS: Final = 30
REFERENCE_REFRESH: Final = timedelta(days=30)
REFERENCE_RETRY: Final = timedelta(hours=6)
REFERENCE_TIMEOUT_SECONDS: Final = 45
# The series the reading is ranked in. The reading is an instantaneous value, so
# the series are the daily instantaneous maxima: `HIXnJ` for the water level (the
# API has no daily mean level) and `QIXnJ` for the discharge, with the daily mean
# `QmnJ` when too few daily peaks are usable. A daily mean would rank every flood
# too high (measured on the Lez: a peak at the 99th percentile of the peaks reads
# as the 99.6th of the means).
REFERENCE_QUANTITIES: Final = {
    HydroMeasurementType.WATER_LEVEL: ("HIXnJ",),
    HydroMeasurementType.DISCHARGE: ("QIXnJ", "QmnJ"),
}
# Quality of a daily value (Sandre nomenclatures 510 and 508): only "pre-validated"
# and "validated" values count, "doubtful" ones do not (on the Lez 6 % of the daily
# discharges were doubtful, among them the highest of the series). A missing code
# does not exclude a value: not every station fills these fields.
REFERENCE_STATUSES: Final = frozenset({12, 16})
DOUBTFUL_QUALIFICATION: Final = 12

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
# The first groundwater search downloads ~60 small requests (about 5 seconds when
# Hub'Eau answers, three times as long when it hangs now and then).
GROUNDWATER_SEARCH_BUDGET_SECONDS: Final = 60

# Hub'Eau sometimes lets a request hang (about one in five to ten), answers 503
# when asked too fast, and on 2026-11-18 served a web page instead of data for a
# day. A request is therefore cut off after 15 seconds and tried up to twice
# more, waiting 2 and then 4 seconds (RETRY_DELAY_SECONDS doubles each time).
REQUEST_TIMEOUT_SECONDS: Final = 15
REQUEST_RETRIES: Final = 2
RETRY_DELAY_SECONDS: Final = 2.0

# One update of a coordinator may take this long (several attempts at 15 s each
# would take about 50 s). The first update runs while Home Assistant sets the
# entry up, so a longer wait would hold up the start; a failure then becomes
# Home Assistant's own "not ready, retry later". A hydrometry update spends it
# on Hub'Eau first and, when that fails, on the Vigicrues fallback.
UPDATE_BUDGET_SECONDS: Final = 40
PRIMARY_BUDGET_SECONDS: Final = 25
FALLBACK_BUDGET_SECONDS: Final = 15
# The history is optional extra data: it must not use up the budget.
HISTORY_BUDGET_SECONDS: Final = 15

# The groundwater catalog asks for many small, usually fast answers (0.1-3 s) at
# once, so a hang would almost always be hit: it is cut off after 12 seconds and
# the request is tried up to twice more (with the same backoff).
BULK_REQUEST_TIMEOUT_SECONDS: Final = 12
BULK_REQUEST_RETRIES: Final = 2

# Vigicrues (Service central Vigicrues) publishes the same measurements Hub'Eau
# distributes, already in metres and cubic metres per second. Its JSON service is
# not documented (data.gouv.fr only names the XML one) and the dataset says it is
# provided in anticipation of a wider offer: it is the fallback for when Hub'Eau
# does not answer, not a source of its own. Same licence (Licence Ouverte).
VIGICRUES_URL: Final = "https://www.vigicrues.gouv.fr/services/observations.json/index.php"
FALLBACK_QUALITY: Final = "Vigicrues (fallback, Hub'Eau unavailable)"

LICENSE_NAME: Final = "Licence Ouverte (Etalab)"

# The author to cite (Licence Ouverte): the producer of the data, with Hub'Eau
# as the distributor. Shown as the device manufacturer.
INSTITUTION_HYDRO: Final = "Hub'Eau · PHyC / Service Central Vigicrues"
INSTITUTION_GROUNDWATER: Final = "Hub'Eau · ADES (BRGM)"

STATION_PAGE_URL: Final = "https://hydro.eaufrance.fr/stationhydro/{code_station}/fiche"
GROUNDWATER_STATION_PAGE_URL: Final = (
    "https://ades.eaufrance.fr/Fiche/PtEau?Code={code_bss}"
)
