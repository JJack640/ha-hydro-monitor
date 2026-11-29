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
| Latest value | `observations_tr?code_entite&grandeur_hydro&size=1&sort=desc` | Every update. |
| History | `observations_tr?code_entite&grandeur_hydro&date_debut_obs=now-27d&timestep=60` | ~700 hourly points, 4 KB compressed. Refreshed every 6 hours. A start older than **30 days answers HTTP 400** (31 days fails); 27 days stay valid in a 28-day February too. |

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
until the client times out. The client therefore uses a 30 s timeout with one
retry for single requests; the bulk requests of the groundwater catalog time out
after 12 s and are retried twice. The catalog calls also have time budgets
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
- `python -m tools.hubeau_contract_check` checks the live APIs against what the
  provider relies on (station list shape, the capability probe, the **magnitude
  of the reference gauge's values, which notices a change of unit** since the API
  names none, the 27-day history, the groundwater probe, details and series) and
  exits 1 on drift. About ten small requests.
