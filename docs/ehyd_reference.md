# eHYD (Austria) provider reference

Technical notes on the eHYD provider (`providers/ehyd/`). Everything marked
*verified* was checked against the live service on 2026-12-10; the captures are in
`ehyd_inventory/` (see "Fixtures and checks").

## 1. What the service is

The "Downloaddienst Hydrographie Österreich" of the Austrian Federal Ministry
(**BMLUK**, Abt. Wasserwirtschaft, portal eHYD): an **OGC API Features** service
(GeoServer) that publishes the current readings of the hydrographic services of the
federal states and of a few operators (TIWAG, VHP, viadonau, E-Werk Reutte, Salzburg AG).

    https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1

- No authentication, no key, gzip. About 0.2 s per request. *Verified.*
- Licence **CC BY 4.0** (data.gv.at points every distribution of the dataset "Aktuelle
  Pegelstände Österreich" to it); registered as an EU high-value dataset. **No attribution
  wording is prescribed anywhere.** Hydro Monitor names the ministry and the state
  service on every entry (device manufacturer `BMLUK · Tirol`, licence sensor
  `CC BY 4.0`) and links the state's own portal as the source. The producers' data are
  raw and carry no guarantee.
- No versioning, no stability promise, no cache headers. The contract check watches it.
- **Only the current value of each station.** There is no archive in this service; eHYD's
  own download pages are JavaScript-rendered and were not verifiable. The provider
  therefore keeps its own history (section 4), which starts with the days the website's
  own diagram endpoints publish (section 4a).
- The readings are "ungeprüfte Rohdaten" (unverified raw data): they may contain
  measurement errors, and README says so.

## 2. Collections used

| Collection (prefix `i000501:`) | Rows | Content |
|---|---|---|
| `pegel_aktuell` | 300 | Gauges. **One quantity per station** (no station has both): Q 268 (266 in m³/s, 2 without value and unit), W 32 (28 in **cm**, 4 lakes in **m ü.A**: Bodensee, Neusiedler See). Whole country 17 KB compressed. |
| `grundwasser_aktuell` | 232 | Groundwater stations, level in **m ü.A** (113 to 1545; no unit field), one value a day. 14 KB compressed. |
| `messstellen_owf` / `_gw` / `_qu` | 798 / 3830 / 97 | Station lists with founding year, office, aquifer area: no coordinates of use, no elevation, and their `hzbnr` is text. **Not used.** |

Fields of a gauge row: `hzbnr` (integer), `messstelle`, `wert`, `einheit`, `zeitpunkt`
(ISO with offset; values are 1.1 hours old at the median, 4.8 at the most), `parameter`
(Q or W), `gewaesser`, `hydrodienst`, `internet` (the state portal's page), `gesamtcode`.
Groundwater rows: `hzbnr`, `messstelle`, `wert`, `zeitpunkt` (a **date**: 203 of 232 are
from yesterday), `bundesland` (null for the five Vienna stations), `datumerrichtung`
(station set up), `transp` (**true = stale**: two stations, last values 2026-11-03 and
2026-09-27) and `farbcode`.

`farbcode` (#DF0101, #FE9A2E, #58FA58, #0080FF, #FFFFFF) is a colour class of the
groundwater situation, but the service explains it nowhere: its WMS style is a single blue
dot and the colour is per row. It is **not interpreted** (a class sensor would need the
legend from the states). Springs: only stations (`messstellen_qu`), no current values.

### Requests

| Purpose | Request |
|---|---|
| The whole country | `collections/i000501:pegel_aktuell/items?f=json` (no paging: the default returns all rows) |
| One station | `...?f=json&filter=hzbnr=200014&filter-lang=cql2-text` (821 bytes; `OR` and `IN (...)` work too) |

`CQL_FILTER` and `properties=` are ignored by the service, `bbox=` works (not used).
If the service ever refuses the filter (HTTP 400 or 501), the client reads the whole
collection and picks the station (17 KB). Only digits are accepted as a station number.
Unknown ids answer with an empty list.

## 3. Mapping to Hydro Monitor

| Service | Hydro Monitor |
|---|---|
| `parameter` Q / W, collection | measurement type discharge / water level / groundwater level |
| `hzbnr` | station id; unique ids `ehyd:{hzbnr}:{type}` |
| `messstelle` | name |
| `gewaesser` | waterbody |
| `bundesland` | locality (groundwater) |
| `hydrodienst` / `bundesland` | operator; institution `BMLUK · {service}` (`Hydrographische Landesdienste` when there is none) |
| `internet` | source URL |
| `einheit` | unit as delivered (`m³/s`, `cm`, `m ü.A`); groundwater `m ü.A` |
| `transp` | quality flag `stale` |

Stations are offered when they deliver now: a gauge with a value of the last day, a
groundwater station with a value of the last week that is not marked stale. On
2026-12-10 that left 266 discharge gauges, 32 water levels and 230 groundwater stations.
Spring discharge is not offered. The name search matches station name, river, state and
number, ignoring case and accents.

## 4. The own history

The service has only the latest value, so each entry keeps what it has seen
(`providers/history.py`, in `.storage/hydro_monitor.ehyd_history_<station>_<type>`, at
most ~25 KB): every new reading is added (the same timestamp is ignored), points older than
31 days are dropped, and the series goes through the same maths as the other providers
(`providers/series.py`): 1-day and 7-day trends are 24-hour means, the 30-day extremes are
the extremes of what has been collected.

The history starts with the days the website publishes (section 4a), so a new entry has
its trends at once. Gaps while Home Assistant is off stay gaps, unless the day's diagram
fills them. The attribute `sample_count` says how many readings there are. There is no
1-hour trend (a reading every half hour at best) and no depth below ground (the service has
no ground level).

## 4a. The diagram endpoints (history, thresholds, statistics)

The eHYD website draws its charts from its own JSON endpoints. They are **undocumented**
(found through the third-party integration `ckadluba/ha-ehyd`, whose Bruno collection lists
them; no code is taken from it), have no stated licence of their own (the same dataset,
CC BY 4.0 per data.gv.at) and no stability promise. *Verified 2026-12-13*, GET, no key,
JSON, 0.4-0.7 s:

    https://ehyd.gv.at/services/Diagram/<kind>?hzbnr=<station number>

| Kind | Content |
|---|---|
| `pegelBgis` | A gauge's **last 7 days** (`categories` as local time `2026-12-06 18:35:00`, sometimes with `:05` seconds; `data` as numbers; Bangs 889 points: 5, 10, 30 minutes depending on the period), the current `wert`/`zp`, `einheit`, `parameter` (`Abfluss`/`Wasserstand`) and the gauge's **marks**: `niedrigwasser`, `mittelwasser`, `erhmittelwasser`, `hochwasser1`, `hochwasser2`, `hochwasser3` (strings; `100000` where a mark does not exist, usually `hochwasser3`). |
| `grundwasserBgis` | A groundwater station's **last 30 daily values** (`points_in_time` as dates, `values` as strings; the newest is often `null`). |
| `grundwasserLongtermBgis` | The station's **statistics per calendar day** (365 rows, a year without 29 February): `min_data`/`min_year`, `max_data`/`max_year`, `mit_data` (the mean), `p5_data`, `p95_data`, `last_year_value`, this year's `data`, and `data_from`/`data_till` (the years the statistics cover: 1996-2025 for Lorüns). A young station has the lists but **every statistic empty** (Achenkirch: 2023-2025). 6-32 KB. |

An unknown station answers HTTP 200 with an empty body (`pegelBgis`) or `null` lists
(`grundwasserBgis`).

How the provider uses them (`providers/ehyd/fetcher.py`, `mapper.py`):

- **History**: once per day and entry (and after a failure one hour later) the 7 or 30 days
  are merged into the station's own history (`ObservationHistory.merge`): a point is taken
  only when none is within 30 minutes (12 hours for groundwater) of it, so the dense start
  has the pace of the live readings and the daily means of the trends keep an even weight.
  Times are Austrian local time and become UTC to the minute; groundwater days are that day
  at 00:00 UTC, like the live reading. A gauge shows its 1-day and 7-day trends and a
  groundwater station a full 30 days at the first update. A failure of the diagram never
  fails the update (15 s timeout, 3 attempts, 25 s budget).
- **Thresholds**: the marks of a gauge are attributes of its value sensor (`thresholds`:
  `low_water`, `mean_water`, `elevated_mean_water`, `flood_1`, `flood_2`, `flood_3`), in
  the unit of the value; a mark that says `100000` is left out. They are not an official
  warning level and not a sensor of their own yet.
- **Groundwater class**: the statistics of the *reading's calendar day* make a coarse
  `HydroReference` (0 = min, 5 = p5, 50 = **mean**, 95 = p95, 100 = max; asked once per day
  of the value). `percentile_rank` and `history_class` place the level among the years like
  Hub'Eau's do for gauges, with these differences: the middle is the mean, not the median,
  and between the tabulated points the rank is interpolated linearly. A station with fewer
  than three years or empty statistics has no reference and says why in the attribute
  `reference_error`.

## 5. Reliability

Hub'Eau's lessons apply from the start: a request is cut off after 15 s and tried up to
three times with 2 s and 4 s pauses (a web page instead of JSON is retried and explained),
and an update has a 40 s budget. The catalog calls have a 30 s budget.

### Known limits

- PEGELONLINE already lists nine of the Austrian Danube gauges (viadonau; the service has
  eleven). Like Kaub in NIWIS and PEGELONLINE they appear once per source, with the source named.
- A gauge or station that loses its value keeps its last reading (the age sensor shows how
  old it is); one that disappears from the service is an error until it returns.
- The state portals (Tirol, Upper Austria, ...) have 15-minute data and histories, and the
  federal eHYD offers archive downloads: both are separate, undocumented sources and not used.

## 6. Fixtures and checks

- `python -m tools.ehyd_discovery` captures the real answers into `ehyd_inventory/`:
  both collections in full (gzip, ~15 KB each), one station through the filter for a gauge
  and a groundwater station, an unknown id, a summary, and the diagram answers
  (`diagram_*`: a discharge gauge and a stage gauge, a groundwater station's 30 days, the
  statistics of a long and a young station, the empty answers for unknown stations). Note
  that a new run replaces the collection captures the tests are tied to; restore them
  (`git checkout ehyd_inventory/pegel_aktuell.json.gz ...`) unless the tests are updated.
- `python -m tools.ehyd_contract_check` checks the live service against what the provider
  relies on (the collections and their fields, units and magnitudes, positions in Austria,
  timestamps, that most stations have a recent value, and the station filter with the two
  reference stations Bangs and Achau) and the three diagram endpoints (Bangs, Lorüns:
  keys, units, the `100000` marker, 365 calendar days, the order min <= p5 <= mean <= p95 <=
  max) and exits 1 on drift. Seven small requests.
