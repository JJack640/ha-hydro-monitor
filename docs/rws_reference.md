# Rijkswaterstaat (Netherlands) provider reference

Technical notes on the Rijkswaterstaat provider (`providers/rws/`, id `rws`). Everything
marked *verified* was checked against the live service on 2026-12-13; the captures are in
`rws_inventory/` (see "Fixtures and checks").

## 1. What the service is

The **WaterWebservices** of Rijkswaterstaat (the Dutch ministry of infrastructure and
water management): a JSON-over-POST service for the catalogue of locations and for
online observations.

    https://ddapi20-waterwebservices.rijkswaterstaat.nl

- No authentication, no key. No gzip is served, so a month of one gauge is 2.4 MB.
  *Verified.*
- Licence **"Publiek domein"** (public domain, data.overheid.nl). Attribution is not
  required; Hydro Monitor still names Rijkswaterstaat on every entry (device
  manufacturer, licence sensor) and links waterinfo.rws.nl as the source.
- The service **moved once**: the old host `waterwebservices.rijkswaterstaat.nl` now
  redirects (HTTP 301) to a project page. The documentation lives at
  rijkswaterstaatdata.nl. A 95 % uptime is promised, no more. The contract check watches
  the new host.
- Only Rijkswaterstaat's own waters (the big rivers, the IJsselmeer, the canals and locks it
  runs, the coast and the estuaries). The regional water authorities (*waterschappen*)
  publish elsewhere and are not covered.
- **No groundwater** and no springs in this service.
- The real-time values are "Ongecontroleerd" (unchecked); checked and final values follow
  later. README says so.

## 2. The three calls

All are `POST` with a JSON body.

| Call | Use | Size |
|---|---|---|
| `/METADATASERVICES/OphalenCatalogus` with `{"CatalogusFilter":{"Compartimenten":true,"Grootheden":true,"Eenheden":true}}` | Locations (`LocatieLijst`: `Locatie_MessageID`, `Code`, `Naam`, `Lat`, `Lon`), quantities (`AquoMetadataLijst`) and which location has which (`AquoMetadataLocatieLijst`) | 1.7 MB, 1.6 s |
| `/ONLINEWAARNEMINGENSERVICES/OphalenLaatsteWaarnemingen` with `LocatieLijst` and `AquoPlusWaarnemingMetadataLijst` | The latest reading of every combination of each location | all 706 levels 3.6 MB (2.7 s), the discharges 0.7 MB, one location 5 to 40 KB |
| `/ONLINEWAARNEMINGENSERVICES/OphalenWaarnemingen` with `Locatie`, `AquoPlusWaarnemingMetadata` and `Periode` | A series in a period, **10-minute steps** | a day 82 KB, 31 days 2.4 MB (3 s); at most 263,088 readings per request |

The quantity is selected by `AquoMetadata`: `Compartiment` `OW` (surface water), `Grootheid`
`WATHTE` (water level, unit `cm`) or `Q` (discharge, unit `m3/s`; nine locations have it in
`m3/d` and are not offered). In the catalogue 706 locations have a level and 199 a discharge
(66 both).

### What an answer looks like

`WaarnemingenLijst` is a list of **groups**. A group is one combination (location, quantity,
datum `Hoedanigheid`, instrument `MeetApparaat`, method `WaardeBepalingsMethode`, ...) with
its readings `MetingenLijst`: `Tijdstip` (ISO with offset), `Meetwaarde.Waarde_Numeriek`,
`WaarnemingMetadata` (`Kwaliteitswaardecode`, `StatuswaardeLijst`, `Referentievlak`).

## 3. What makes this service awkward (all verified)

- **Many old groups.** A location's latest-values answer holds a group for every combination
  it ever had, mostly with last readings from years ago (Lobith has 12 for the level, 15 for
  the discharge; one answer for Maastricht had 20 groups, 32 KB). Only about 311 water level
  and 110 discharge locations have a reading younger than a day.
- **One level, two datums.** A location can have the same level against two datums at once:
  Maastricht (Borgharen) shows 3914 cm NAP and 4147 cm TAW (the Belgian datum), 233 cm
  apart; Elsloo and Eijsden likewise. NAP is the Dutch datum, MSL the mean sea level, TAW
  the Belgian one. The provider ranks NAP, then MSL, then TAW, and an entry **keeps the
  datum it started with** (`HydroStation.elevation_system`), so the history never mixes two.
- **Two groups of the same datum**: different instruments or methods (Lobith's discharge has
  `F230`, two decimals, and `RWSM-F232`, rounded). The one with the newest reading is used.
  The values agree.
- **Sentinels and junk.** `99999` stands for "no value" (seen at `lobith.bovenrijn.haven`),
  quality code `99` is "invalid", stale groups hold values such as 12015 or 1223920, and
  discharges are often `0.0` (lock inlets) or negative (pumped or tidal waters). Values
  outside a plausible range (level -2000 to 9000 cm, discharge -1000 to 40000 m³/s) and
  quality code 99 are dropped.
- **Errors.** A refused request is HTTP 400 with the reason in the body, keyed by the bad
  parameter (`{"locations[0]": "Locatie 'x' niet gevonden. ..."}`,
  `{"aquoPlusObservationMetadata": "Er moet minstens 1 ..."}`) or
  `{"Succesvol": false, "Foutmelding": "Het maximaal aantal waarnemingen (263088) is
  overschreden. ..."}`. A combination without data in the period answers HTTP **204** with an
  empty body.
- **Not a depth.** A level is in centimetres against a datum (a canal above a lock can be
  1285 cm NAP), not a depth, and canal and lock gauges show *regulated* levels, not river
  stages.

## 4. Mapping to Hydro Monitor

- Station id = the location `Code` (e.g. `lobith.bovenrijn.tolkamer`), unique ids
  `rws:{code}:{type}`. Name `Naam`, position `Lat`/`Lon`, country `NL`, institution
  Rijkswaterstaat, licence "Public domain", datum as `elevation_system`.
- Types: `water_level` (cm, shown as `cm`) and `discharge` (m³/s). A location has the types
  it has a usable reading for; the config flow offers a location per type only when it
  delivers a reading of the last 24 hours.
- **Config flow** (`catalog.py`): the catalogue (1.7 MB) and one latest-values request per
  type for all its locations (3.6 MB for levels), once per config flow, in memory. Sorted by
  distance without a radius; a search by name or code, ignoring case and accents. The
  setup itself (`get_station`) needs only one 5 to 40 KB request for one location, not the
  catalogue.
- **Update** (`fetcher.py`, every 10 minutes): a new entry downloads the last 31 days of the
  chosen group once (one 2.4 MB request) and has its trends and extremes at once. Later
  updates ask only for the last three hours, after a gap (Home Assistant was off) for the
  gap. The history is stored per entry (storage `rws_history_<code>_<type>`): a point every
  10 minutes for the last three hours (the 1-hour trend needs them) and one per half hour
  before (`ObservationHistory.add_many` and `compact`), 31 days.
- **Sensors**: value, 1-hour, 1-day and 7-day change, trend state, 30-day maximum and
  minimum, time of the last measurement, and its age. No percentile or class (the service has
  no daily history) and no depth below ground. The update budget is 60 s, a request is cut off
  after 30 s and tried up to twice more (2 s and 4 s pauses; a web page instead of JSON is
  retried and explained).
- **Tide.** A gauge on the coast or an estuary swings by metres every few hours; a 1-hour or
  1-day "trend" there only tells the phase of the tide. A gauge is called tidal when its last 24
  hours (at least 20 of them known) have at least three turns, each at least 20 cm (1 m³/s)
  and 30 % of the range. It then keeps its value and its 30-day extremes, has **no trends**,
  and its value sensor shows `quality_flag: tidal`. Seen: Yerseke -174 to +245 cm in a day,
  Walsoorden -202 to +257 cm; Lobith and the canal gauges are not tidal. A canal that is
  pumped in a daily rhythm could be mislabelled: only its trends are left out.

## 5. Reliability

A request is cut off after 30 s and tried up to twice more (waiting 2 and 4 s); an HTTP 400
with a reason is not retried (waiting does not change it); an update has a 60 s budget and the
catalog calls 60 s. A failed update leaves the entry's history alone.

### Known limits

- The regional water authorities' data (many more gauges) are not here.
- No forecasts; no groundwater (the Dutch BRO/DINO is a separate service).
- Real-time readings are unchecked.
- Some locations show a regulated level (canals, locks, harbours), and some stop delivering:
  they then keep their last reading, and the age sensor shows how old it is.

## 6. Fixtures and checks

- `python -m tools.rws_discovery` captures real answers into `rws_inventory/`, trimmed to
  reference locations (Lobith with level and discharge, a harbour that stopped, Maastricht
  with two datums, tidal Yerseke and Eemdijk, a canal above a lock, Helmond, and a silent
  location): the catalogue, the latest values (together and per location), three days of five
  series, the four error answers (unknown location, no metadata, too long a period, HTTP 204)
  and a summary with the counts of the whole catalogue. A new run replaces the captures the
  tests are tied to; restore them (`git checkout rws_inventory`) unless the tests are updated.
- `python -m tools.rws_contract_check` checks the live service: the catalogue lists and counts,
  the shape of the latest values of all levels and discharges and that enough of them deliver
  (at least 150 and 60), the reference stations Lobith and Yerseke (datum, unit, plausible
  value, a reading of the last hours), a day of Lobith at 10-minute steps, and that an unknown
  location is refused with its name. Exits 1 on drift. Five requests, about 6 MB.
