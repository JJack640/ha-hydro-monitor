# Hub'Eau provider reference

Technical notes on the Hub'Eau provider (`providers/hubeau/`). Everything marked
*verified* was checked against the live service on 2026-11-22 to 2026-11-29;
the captures are in `hubeau_inventory/` (see "Fixtures and checks").

## 1. What Hub'Eau is

The open API platform of the French water information system (SIE), run by the
OFB. It republishes the raw ("quasi real time") data of the national data banks
through simple REST APIs. Hydro Monitor uses two of them:

| API | Base URL | Data | Source |
|---|---|---|---|
| Hydrometry v2 | `https://hubeau.eaufrance.fr/api/v2/hydrometrie` | Water level (H) and discharge (Q) of ~4200 stations in service | PHyC platform of the Service Central Vigicrues (ex-SCHAPI), via the DREALs; refreshed every 5 minutes, history one month |
| Piezometry v1 | `https://hubeau.eaufrance.fr/api/v1/niveaux_nappes` | Groundwater levels of ~1800 stations with real-time data (of 23 355 stations in all) | ADES portal (BRGM); hourly values, integrated daily |

- No authentication, no key. *Verified.* Responses are gzip-compressed.
- Licence **Licence Ouverte (Etalab)**: free use incl. commercial, **the author
  must be cited**. Hydro Monitor shows the producer as the device manufacturer
  (`Hub'Eau · PHyC / Service Central Vigicrues` and `Hub'Eau · ADES (BRGM)`) and
  the licence name as a sensor.
- The terms of use (CGU §5.2.2) ask clients to use filters (area, time, `fields`)
  and compression and refuse abuse. The provider asks for areas and a few
  fields only, and caches what is big.
- The data are raw and unchecked (`Non qualifiée` in most rows); discharge is
  mostly *calculated* from the water level. The quality text is shown as the
  `quality_flag` of the observation.
- Version 1 of the hydrometry API was shut down on 2025-05-05 (answers 403), v3
  does not exist (404).

## 2. Endpoints used

### Hydrometry

| Purpose | Request | Notes |
|---|---|---|
| Stations nearby | `referentiel/stations?latitude&longitude&distance=200&en_service=1&fields=...` | One request; HTTP **206** means "more pages", not an error; paging via `next`. |
| All stations (name search) | `referentiel/stations?en_service=1&size=5000&fields=...` | 4213 stations, 1.2 MB raw, ~11 s. Cached 24 h (`.storage/hydro_monitor.hubeau_catalog`). |
| One station | `referentiel/stations?code_station=...` | At setup. |
| Which stations deliver | `observations_tr?code_entite=a,b,c&grandeur_hydro=H\|Q&date_debut_obs=now-3h&fields=code_station` | `code_entite` takes comma-separated codes (100 per request). The station list does **not** say which quantity a station has (52 of 62 stations near Strasbourg deliver H, 43 also Q), so a station is only offered after it reported in the last 3 hours. |
| Recent rows | `observations_tr?code_entite&grandeur_hydro&date_debut_obs=now-6h&size=200&sort=desc` | Every update: the stations' own pace (10-15 minutes), newest first. The first row is the value, the rows of the last hour give the 1-hour trend. A station silent for more than 6 hours is asked for its newest observation (`size=1`, no start). |
| History | `observations_tr?code_entite&grandeur_hydro&date_debut_obs=now-27d&timestep=60` | ~700 hourly points, 4 KB compressed. Refreshed every 6 hours. A start older than **30 days answers HTTP 400** (31 days fails); 27 days stay valid in a 28-day February too. |
| Daily history | `obs_elab?code_entite&grandeur_hydro_elab=HIXnJ\|QIXnJ\|QmnJ&date_debut_obs_elab=today-30y&fields=date_obs_elab,resultat_obs_elab,code_statut,code_qualification` | One request, ~11 000 rows for 30 years (below the 20 000 of a page; the API refuses to page beyond that). Rows since 2013 for the Rhine at Strasbourg (5080 rows, 3 s, 490 KB raw). Only daily values exist beyond the last month. Downloaded in the background, see "The station's own history". |

The reference series are daily *instantaneous* maxima: `HIXnJ` (water level; the API has
no daily mean level) and `QIXnJ` (discharge peak), with the daily mean `QmnJ` when too few
peaks are usable. Status (`code_statut`: Sandre 510, 0 none, 4 raw, 8 corrected, 12
pre-validated, 16 validated) and qualification (`code_qualification`: Sandre 508, 0
unknown, 12 doubtful, 16 not qualified, 20 good) come with every row.

### Vigicrues (fallback)

| Purpose | Request | Notes |
|---|---|---|
| Recent measurements when Hub'Eau does not answer | `https://www.vigicrues.gouv.fr/services/observations.json/index.php?CdStationHydro=<code>&GrdSerie=H\|Q&FormatSortie=simple` | `Serie.ObssHydro` = `[[epoch_ms, value], ...]` in **metres** and **m³/s** (Strasbourg: H 1230 points, Q 29). The same producer and the same Licence Ouverte as Hub'Eau's data (the Service central Vigicrues, SCHAPI). **The JSON service is not documented**: data.gouv.fr only names the XML one (`observations.xml`, which its own check answers with HTTP 400) and says the feed is provided "in anticipation of a wider offer" in the national HYDRO database, so it may change. It is therefore a fallback only; the contract check watches it. Vigicrues rounds levels to the centimetre. |

### Piezometry

| Purpose | Request | Notes |
|---|---|---|
| Stations with data in an area | `chroniques_tr?bbox&date_debut_mesure=now-24h&fields=code_bss,latitude,longitude` | The rows carry the position. This is the "real-time stations" filter: the station list's `date_fin_mesure` is not (it also holds stations ADES only updates every few days, which have no real-time series: in the Alsace box 19 stations pass that filter, only 6 have a real-time series). |
| All real-time stations | the same request for 24 boxes of France | The API does not page past 20 000 rows (page 2 at that size answers HTTP 400), and a day of all stations is ~40 000 rows, so France is asked in boxes; a box that overflows is split in four. ~4 s. |
| Station details | `stations?code_bss=a,b,c&fields=...` | 100 codes per request (checked with 120). `altitude_station` is **text** here, a number in the series. |
| Series | `chroniques_tr?code_bss&sort=desc&size=800&fields=date_mesure,niveau_eau_ngf` | ~33 days hourly. `code_bss` contains a `/` (e.g. `01673X0009/F`), which is how the provider tells groundwater station ids from hydrometry codes. |

The groundwater name search lists the ~1800 stations once (the area requests,
then the details) and caches them 24 hours in
`.storage/hydro_monitor.hubeau_groundwater_catalog` (~0.5 MB); it matches station
name, commune, aquifer and code.

### Reliability

Typically 0.1 to 5 seconds, but roughly **one request in five to ten hangs**
until the client times out, Hub'Eau answers 503 when asked too fast, and on
**2026-11-18** it served a web page instead of data to every request for about a
day (reported by the other Hub'Eau integration, `benlepa0/hubeau-ha`, which found
requests hanging up to two minutes before the 503). The client therefore cuts a
request off after **15 s** and tries up to **three times**, waiting 2 and then 4
seconds; a web page instead of JSON is retried like a timeout and ends in the
message "Hub'Eau answered with a web page instead of data". The bulk requests of
the groundwater catalog time out after 12 s with the same retries.

An update has a **budget of 40 s** (25 s for Hub'Eau, 15 s for the Vigicrues
fallback; the optional hourly history gets its own 15 s). The first update runs
while Home Assistant sets the entry up, so a hanging Hub'Eau can no longer hold
up the start for minutes: past the budget the update fails into Home Assistant's
own "not ready, retry later". When Hub'Eau fails, the Vigicrues fallback keeps the
entry alive (see below). The catalog calls also have time budgets
(nearby 20 s, name search 45 s, groundwater name search 60 s), after which
Hub'Eau counts as unavailable and the other providers fill the list.

## 3. Mapping to Hydro Monitor

| Hub'Eau | Hydro Monitor |
|---|---|
| `H` in **mm** | Water level in **cm** (divided by 10) |
| `Q` in **l/s** | Discharge in **m³/s** (divided by 1000) |
| `niveau_eau_ngf` (m NGF) | Groundwater level, unit `m NGF` |
| `altitude_station - niveau_eau_ngf` | Depth below ground surface (`depth_below_ground`, m) |
| `libelle_qualification_obs` | `quality_flag` |
| `code_station` / `code_bss` | station id; unique ids `hubeau:{id}:{type}` |
| `libelle_station` / `libelle_pe` | name |
| `libelle_cours_eau` | waterbody |
| `libelle_commune` / `nom_commune` | locality |
| `noms_masse_eau_edl` / `codes_masse_eau_edl` | hydrogeological region |

Water level and discharge entries get the raw-series sensors: value, 1-day and
7-day trend, trend state, 30-day low and high, last measurement, measurement
age. Groundwater adds the depth below ground surface. None of NIWIS's
classifications, deciles or reference statistics exist here, and there is no
water level state (that is PEGELONLINE's).

The trends compare the mean of the last 24 hours with the mean of the day (week)
before (shared code in `providers/series.py`, also used by PEGELONLINE). The
"30-day" low and high of water level and discharge span up to **27 days**
(the API's history limit); groundwater has ~33 days.

### The 1-hour trend

For stations that publish every few minutes (Hub'Eau and PEGELONLINE gauges, not
NIWIS or groundwater) the sensor **1-hour trend** is the change within the last
hour: the slope of a line fitted to the measurements of that hour (at least four;
a station publishing hourly uses its newest four points when they span at most six
hours), times one hour. A mean over many hours would hide a flood rise (the other
integration measured 6 cm/h from a 12-hour fit on a day the river rose 125 cm/h);
two single readings show every bit of noise. It is only given for a fresh
measurement (at most 3 hours old): a rate "within the last hour" of a value that is
days old would mislead. On tidal gauges it follows the tide.

### The station's own history

Hub'Eau entries for water level and discharge rank the current value in the
station's own history of daily values (up to 30 years), because a single reading says
little on its own: 0.27 m is a marked low water on one river and a dry bed on another.

- **Where it comes from**: `obs_elab`, one request per quantity, downloaded **in the
  background** (the first update never waits for it) and kept in Home Assistant's
  storage (`.storage/hydro_monitor.hubeau_reference_<station>_<type>`), recalculated
  every 30 days; a failed download is retried after 6 hours and an older history is
  kept meanwhile. A station that has no usable history is remembered as such for the
  month (and the reason is shown) instead of being downloaded every day.
- **What counts**: a daily value counts when its status is pre-validated or
  validated (or absent: not every station fills the field) and its qualification is
  not "doubtful". The history needs at least three years (1095 days) of such values.
  The other integration measured on the Lez that 6 % of the daily discharges were
  doubtful, among them the highest of the series (239 m³/s against 94 m³/s for the
  highest good one), so the filter changes the extremes a lot.
- **The Rhine at Strasbourg** (the first real test): the water level has 5016 usable
  daily maxima since 2013 (64 not validated left out), median 149.6 cm, so the 118 cm
  of late November 2026 ranks at 1.7 %: very low. The discharge has none: 3858 of 4937
  daily peaks (and 4241 of 4935 means) are doubtful, leaving 1079 and 694 usable days,
  and the sensor says exactly that. A normal outcome, not an error.
- **Rank** = the share of days that were lower (non-exceedance), by interpolation in a
  table of percentiles. Rank 8 means lower than 92 % of the days: low water. This is
  the opposite reading of the hydrologists' Q95 (the flow exceeded 95 % of the time).
- **Class**: very low (below the 5th percentile), low (to the 25th), normal (to the
  75th), elevated (to the 90th), high (to the 99th), very high (to the 99.9th),
  extreme. **A convention of this project, not official indices**: the French
  regulations describe low water by the QMNA5 and the VCNx and floods by return
  periods fitted to annual maxima, none of which are percentiles of a daily series.
  Not a flood warning (see vigicrues.gouv.fr).
- **Reliability**: a percentile needs ten days above it to mean something (the 99.9th
  of three years rests on a single day); the highest percentile that has them is
  shown as the attribute `reliable_up_to_percentile`.
- A water level is an instantaneous reading ranked among daily *maxima*, so it reads
  slightly low (the API has no daily mean level); a discharge is ranked among the
  daily *peaks* (`QIXnJ`), not the means, which would rank every flood too high (a peak
  at the 99th percentile of the peaks is the 99.6th of the means on the Lez).
- Attributes of both sensors: `reference_status` (ready / calculating / unavailable),
  `reference_error`, `reference_quantity`, `reference_days`, `reference_years`,
  `reference_start`, `reference_end`, `reference_median`, `reference_minimum`,
  `reference_maximum`, `reference_maximum_date`, `reliable_up_to_percentile`,
  `excluded_values`.

### Fallback to Vigicrues

When the recent request fails after its retries (or does not answer within its
25 s), the same measurements are asked from Vigicrues (converted to Hub'Eau's units,
so mapping and trends stay the same). The observation's quality attribute then reads
"Vigicrues (fallback, Hub'Eau unavailable)". One warning is logged when the fallback
starts and one note when Hub'Eau answers again. While it lasts, the hourly history
and the station history are not downloaded (the cached ones stay). If Vigicrues
fails too, the update fails and the message names both. Groundwater has no fallback.

### Depth below ground

Hub'Eau's own `profondeur_nappe` is measured from the **measurement mark** (the
top of the piezometer), which lies between 1.9 m below and 0.96 m above the
ground in the Alsace stations checked (Schorbach: at ground level). The provider
therefore computes the depth as ground altitude minus water level, which is the
distance from the ground surface that the sensor's description promises. A
station without an altitude gets no depth sensor value.

### Known limits

- A station is offered when it reported in the last 3 hours (hydrometry) or the
  last day (groundwater). A station with a long outage disappears from the list
  until it reports again; one that stops after being cached stays listed for up
  to a day and then shows unavailable sensors.
- Discharge is mostly calculated from the water level (`Calculée`) and often
  `Non qualifiée` or `Douteuse`; at the Rhine at Kehl it is sparse.
- A site may split its quantities over stations (Kehl: H on `A060005050`, Q on
  `A060005051`), so a gauge can appear once per quantity.
- Discharge is silent for days at some stations (the Rhine at Strasbourg: no value
  in the last five days): the old value and its age are shown, but no 1-hour trend.
- The Vigicrues fallback depends on an undocumented service (see above) and only
  exists for hydrometry.
- Many groundwater stations report once a day (the newest value can be 12 to
  24 hours old, `measurement_age` shows it).
- Real-time groundwater stations exist about 1800 times in France, 6 in the
  Alsace area around Strasbourg; far from France the nearby list is empty (the
  name search still finds them).
- Overseas departments are not covered by the nationwide groundwater list (the
  boxes are metropolitan France and Corsica).
- No springs.

## 4. Fixtures and checks

- `python -m tools.hubeau_discovery` captures real responses into
  `hubeau_inventory/`: stations around Strasbourg (paged and in one page), a
  national sample, the capability probes, latest values and 27-day histories of
  the Rhine at Kehl (H and Q) and a small river, the error answers, and the
  piezometry captures (real-time stations of an Alsace box, their details and
  the series of Schorbach and Voyer).
- `python -m tools.hubeau_discovery --only reference` captures just the daily
  history (gzip, ~30 KB each), the recent rows and Vigicrues' answer for the Rhine
  at Strasbourg.
- `python -m tools.hubeau_contract_check` checks the live APIs against what the
  provider relies on (station list shape, the capability probe, the **magnitude
  of the reference gauge's values, which notices a change of unit** since the API
  names none, the 27-day history, the groundwater probe, details and series) and
  exits 1 on drift. About ten small requests. It also checks the newest hours (at least
  four rows, newest first), the daily history (fields, magnitude, and the vocabulary of
  the status and qualification codes the station history filters on: a new code would
  change what it keeps without anyone noticing) and the Vigicrues fallback (series
  shape, magnitude).

## 5. Prior art

The French integration [`benlepa0/hubeau-ha`](https://github.com/benlepa0/hubeau-ha)
(MIT, hydrometry only) was read on 2026-11-29 and shaped four things here: the
timeouts and retries after the 2026-11-18 outage, the 1-hour trend, the ranking in the
station's own history with its quality filter, and the Vigicrues fallback. Everything
was re-implemented and checked against the live services; no code was copied. The
Sandre status and qualification codes are public nomenclatures.
