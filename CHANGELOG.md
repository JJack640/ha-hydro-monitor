# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## v0.7.0-beta1 (2026-12-13)

Pre-release: adds Rijkswaterstaat (the Netherlands) as a fifth data provider. Existing
NIWIS, PEGELONLINE, Hub'Eau and eHYD entries are unchanged. The Marketplace (and HACS)
keep offering v0.5.0 as the stable version; switch on **Pre-release** on the Hydro Monitor
page to try this one.

### Added

- **Rijkswaterstaat (Netherlands)** as the fifth data provider (id `rws`): the water level
  (cm against NAP, MSL or TAW) and the discharge of about 310 and 110 locations of the big
  rivers, canals, lakes, the coast and the estuaries, from the public-domain
  WaterWebservices. A new entry starts with the last 31 days of the service's 10-minute
  series, so the 1-hour, 1-day and 7-day trends and the 30-day extremes are there at once.
  Setup asks the service for the one location, never for its catalogue.
- Tidal gauges are recognised from their last 24 hours: they keep the value and the 30-day
  extremes, have no trends (they would only tell the phase of the tide), and the value
  sensor shows `quality_flag: tidal`.
- A level that a location publishes against two datums (Maastricht: NAP and TAW, 233 cm
  apart) uses NAP first and keeps the datum it started with, so a history never mixes two.
- `tools/rws_discovery.py`, `tools/rws_contract_check.py` and `docs/rws_reference.md`.
- Observation history: `add_many` and `compact` (a point every 10 minutes for the last hours,
  one per half hour before).

## v0.6.0-beta2 (2026-12-13)

Pre-release: eHYD (Austria) gets its history, its marks and a groundwater class from
the eHYD website's own data. Entries added with beta1 keep working and pick all of it up
on the next update.

### Added

- eHYD: **trends at once.** A new entry used to collect readings for days before its
  1-day (about two days) and 7-day trend (about eight days) appeared. It now starts with
  the last 7 days of a gauge or the last 30 days of a groundwater station that the eHYD
  website publishes (thinned to the pace of the live readings, merged into the entry's
  history, asked once a day, which also fills a gap while Home Assistant was off).
- eHYD **groundwater class**: `percentile_rank` and `history_class` place a station's level
  among the years, from the website's statistics of the same calendar day (minimum, 5th
  percentile, mean, 95th percentile, maximum). Stations with fewer than three years or
  without published statistics (a young station, e.g. Achenkirch) have none and say why
  in `reference_error`. The middle of the table is the mean, not the median.
- eHYD gauges list the **marks** the service publishes (low water, mean water, elevated
  mean water, flood 1 to 3) in the attribute `thresholds` of the value sensor.
- README and `docs/ehyd_reference.md` say that the readings are unverified raw data.

### Notes

- The diagram endpoints are undocumented website data. The contract check
  (`python -m tools.ehyd_contract_check`) watches them, and a failure never fails an
  update: the entry carries on with the readings it collected.

## v0.6.0-beta1 (2026-12-13)

Pre-release: adds eHYD (Austria) as a fourth data provider, for gauges and
groundwater, and a French translation. Existing NIWIS, PEGELONLINE and Hub'Eau
entries are unchanged. The Marketplace (and HACS) keep offering v0.5.0 as the stable
version; switch on **Pre-release** on the Hydro Monitor page to try this one.

### Added

- eHYD, the current readings of the Austrian hydrographic services as published by the
  Federal Ministry (BMLUK) under CC BY 4.0:
  - **discharge, water level and groundwater level** of about 300 gauges and 230
    groundwater stations, found by distance (there is no radius, so Austrian stations are
    among the nearest from Munich or Salzburg) or by name, river or state. Only stations
    with a recent value are offered. Lakes report their level in m ü.A, other gauges in
    cm.
  - The service only knows the **current value**, so each entry collects its own history
    (kept in Home Assistant's storage, at most 31 days) and calculates the 1-day and
    7-day trends and the 30-day low and high from it. A new entry shows the value and
    its age at once; the 1-day trend appears after about two days, the 7-day trend after
    about eight. There is no 1-hour trend.
  - The ministry and the state service are named on every entry (device manufacturer,
    licence sensor), the state's own page is the source link, and a groundwater station
    that has not transmitted lately is marked `stale`.
- `docs/ehyd_reference.md`, the capture tool `tools/ehyd_discovery.py` (real answers in
  `ehyd_inventory/`) and the on-demand contract check `python -m tools.ehyd_contract_check`
  (fields, units, magnitudes, positions, that the service is not stalled, and the station
  filter).
- `providers/history.py`: a station's own history of readings, for providers that publish
  only the latest value.

- **French translation**: the setup dialog, the sensor names and states, the device
  names and models, the config entry titles and the explanations of the sensors
  (`description` attribute) follow a Home Assistant set to French
  (`translations/fr.json`, `localization.py`, `sensor_glossary.py`). Home Assistant
  languages other than English, German and French still show English. Tests keep the
  three translation files on the same keys and placeholders.

### Changed

- The README and `hacs.json` say "Germany, France and Austria".

---

## v0.5.0 (2026-12-10)

First stable release with **Hub'Eau (France) as a third data provider**, for river
gauges and groundwater. It is `v0.5.0-beta1` and `v0.5.0-beta2` (see below for the
details) with no further changes: the code ran on a real Home Assistant for ten days
without an error from Hub'Eau, and the weekly contract check found no drift.

---

## v0.5.0-beta2 (2026-11-30)

Pre-release on top of `v0.5.0-beta1`. The Marketplace (and HACS) keep offering
v0.4.0 as the stable version; switch on **Pre-release** on the Hydro Monitor page
to try this one.

What the other Hub'Eau integration ([`benlepa0/hubeau-ha`](https://github.com/benlepa0/hubeau-ha))
does better, reworked and checked against the live services (see
`docs/hubeau_reference.md`, "Prior art"). Nothing was copied.

### Added

- **1-hour trend** for PEGELONLINE and Hub'Eau gauges: the change within the last
  hour, from a line fitted to that hour's measurements (a 12- or 24-hour mean hides a
  flood rise). Only for a fresh measurement; follows the tide on tidal gauges. The
  Hub'Eau update now asks for the last hours at the stations' own pace instead of one
  value.
- **Station history for Hub'Eau water level and discharge**: **Percentile in station
  history** and **Class in station history** (very low to extreme) rank the current
  value in the station's own validated daily values (up to 30 years, from `obs_elab`;
  not validated and doubtful values left out; at least three years needed). Calculated
  in the background and kept in storage, so setting up an entry never waits for it;
  stations without a usable history say why in the sensors' attributes (the discharge
  of the Rhine at Strasbourg is mostly doubtful). The classes are a convention, not
  official indices.
- **Vigicrues fallback** for Hub'Eau gauges: when Hub'Eau does not answer, the same
  measurements come from Vigicrues, marked in the quality attribute. Vigicrues'
  JSON service is undocumented, so it is a fallback only and the contract check
  watches it.
- The contract check covers the newest hours, the daily history (including the
  vocabulary of its status and qualification codes) and the Vigicrues fallback.

### Changed

- Hub'Eau requests are cut off after 15 s and tried three times with a growing pause
  (Hub'Eau hangs, answers 503 when asked fast, and served a web page instead of data
  for a day on 2026-11-18); a web page instead of JSON is retried and explained. An
  update has a 40 s budget, so a hanging Hub'Eau can no longer hold up the start of
  Home Assistant for minutes.
- Existing PEGELONLINE entries gain the 1-hour trend, and the Hub'Eau entries the
  1-hour trend and the two station history sensors, when Home Assistant restarts.

---

## v0.5.0-beta1 (2026-11-29)

Pre-release: adds Hub'Eau (France) as a third data provider, for river gauges
and groundwater. Existing NIWIS and PEGELONLINE entries are unchanged. The
Marketplace (and HACS) keep offering v0.4.0 as the stable version; switch on
**Pre-release** on the Hydro Monitor page to try this one.

### Added

- Hub'Eau, the open data platform of the French water information system
  (Licence Ouverte Etalab; the source is named on every entry):
  - **water level and discharge** of the gauges in service all over France,
    shown in cm and m³/s like the German providers. Only gauges that reported
    in the last hours are offered, because the API does not say which quantity
    a gauge has. Same sensors as PEGELONLINE entries, without the position
    against mean low and high water.
  - **groundwater level** of the ~1800 stations with real-time data (level in
    m NGF, trends, 30-day extremes) and the **depth below ground surface**. The
    depth is calculated from the station altitude: the API's own value is
    measured from the top of the piezometer, which lies up to two metres from
    the ground.
- Search by name for French stations from anywhere, for gauges (river,
  station or commune) and for groundwater (station, commune, aquifer or code).
  The national lists are downloaded once and cached for 24 hours.
- `docs/hubeau_reference.md`, the capture tool `tools/hubeau_discovery.py`
  (real responses in `hubeau_inventory/`) and the on-demand contract check
  `python -m tools.hubeau_contract_check`, which also notices a change of unit.

### Changed

- The README and `hacs.json` say "Germany and France".
- Providers can now name the sensors they fill per measurement type
  (`observation_sensor_keys_by_type`) and can offer their own name search
  (`async_search_stations`). The trend and extremes calculation of raw series
  moved to `providers/series.py`, shared by PEGELONLINE and Hub'Eau.

### Fixed

- A PEGELONLINE **discharge** entry no longer creates the sensor "Water level
  vs. mean low/high", which only exists for water levels and was permanently
  unavailable there. (Entries added so far are water levels and unaffected; an
  existing discharge entry keeps the unavailable sensor until it is removed
  from the entity list.)

---

## v0.4.0 (2026-11-22)

First stable release with **PEGELONLINE as a second data provider**. It is
`v0.4.0-beta1` (see below for the details) plus the changes for Home Assistant
2026.11, where HACS became the built-in Marketplace. Nothing changed in how the
integration works since the beta.

### Added

- PEGELONLINE (federal waterways, water level and discharge every 15 minutes),
  with one station list for both providers that names each station's source,
  and the new sensor **Water level vs. mean low/high**. Existing NIWIS entries
  are unchanged. See `v0.4.0-beta1` below and `docs/pegelonline_reference.md`.

### Changed

- The manifest declares the categories `weather_alerts` and `water`, which the
  Marketplace uses to sort integrations (the HACS check warned that they were
  missing).
- README: installation through the Marketplace (Home Assistant 2026.11 and
  newer), including the **Pre-release** switch, next to the HACS steps for older
  versions.
- Tests and CI run on Python 3.14, which Home Assistant 2026.11 requires (they
  ran on 3.13 against Home Assistant 2026.2). `pytest.ini` sets
  `asyncio_mode = auto`, without which all tests error with current versions of
  the Home Assistant test plugin.

---

## v0.4.0-beta1 (2026-10-23)

Pre-release: adds PEGELONLINE as a second data provider. HACS keeps offering
v0.3.1 as the stable version; enable beta versions in HACS to try this one.

### Added

- **PEGELONLINE as a second data provider** (federal waterways and shipping
  administration, REST API v2, licence DL-DE->Zero-2.0, no key). It adds
  water level and discharge gauges NIWIS does not have, including the Hamburg
  gauges and the tidal gauges, with values every 15 minutes (some gauges every
  minute) instead of daily values. Details: `docs/pegelonline_reference.md`.
  - The setup dialog shows the nearest stations of both providers in one list,
    each entry naming its source. A gauge that is in both services appears
    twice; you can add both.
  - PEGELONLINE entries get the value, the 1-day and 7-day trend and trend
    state, the 30-day low and high, the last measurement and its age, and a
    new sensor **Water level vs. mean low/high** (PEGELONLINE's own
    classification against the gauge's mean low and mean high water). They do
    not get NIWIS's low-water class, deciles or reference statistics.
  - On PEGELONLINE entries the trends compare the mean of the last 24 hours
    with the mean of the day (week) before, because two single readings only
    show the phase of the tide at tidal gauges.
  - `python -m tools.pegelonline_discovery` captures real responses as test
    fixtures; `python -m tools.pegelonline_contract_check` checks the live
    service for drift.

### Changed

- Internal: the code now talks to data providers through a common interface
  (`providers/base.py`, registry in `providers/__init__.py`). NIWIS runs
  through it unchanged: entity ids, device identifiers, config entry ids and
  sensor values stay exactly as they were.
- The station list in the setup dialog names the data source of each station,
  and a failed connection reports "Could not connect to the data providers".

---

## v0.3.1 (2026-10-23)

Fixes the trend sensors, which showed wrong values for everything except
groundwater, and ships a new logo.

### Fixed

- **Trend sensors** (1-day and 7-day trend, trend state and trend arrow) now
  judge each measurement type on its own scale. Until now every value was
  treated as metres and shown in "mm", which is only right for groundwater:
  a discharge fall of 1.6 m³/s was shown as -1600 mm, and any discharge
  change above 0.025 m³/s counted as a strong trend.
  - Water level: change in cm; stable below 1 cm, strong from 25 cm.
  - Discharge and spring discharge: change in m³/s resp. l/s; stable below
    2 %, strong from 25 % of the earlier value, so small brooks and large
    rivers are comparable.
  - Groundwater is unchanged (millimetres, same thresholds).
  - Home Assistant may show a one-time "unit changed" notice for the trend
    sensors of water level, discharge and spring discharge (Developer tools →
    Statistics); accepting it keeps their history.

### Changed

- New logo: a flat water-drop gauge with a live-data signal, instead of the
  detailed landscape illustration that was unreadable at small sizes. The
  brand images now follow Home Assistant's specification (`icon.png` 256×256
  and `icon@2x.png` 512×512, trimmed, with transparency); the separate,
  identical `logo.png` is gone because the icon is used as the fallback. The
  vector source is in `docs/brand/icon.svg`.
- The `User-Agent` sent to NIWIS now reports the real version (it still said
  `0.3.0-alpha2`).

---

## v0.3.0 (2026-10-22)

First regular (non-pre-release) release, and the first one HACS can list.
Hydro Monitor was accepted into the HACS default repository list on
2026-10-18, but did not appear in HACS: HACS determines a repository's
version from its latest *regular* release, and every earlier release here was
a GitHub pre-release, so HACS's data generator dropped the repository
("Missing version data"). The code is the same as `v0.3.0-beta3` plus the
fix below.

### Fixed

- **System information**: an entry that is not loaded (for example while
  retrying setup during a NIWIS outage) no longer makes the System
  information page raise `AttributeError` and show an error for Hydro
  Monitor. Such entries are still counted under "Configured entries" and are
  skipped for the station details. Reported in the HACS default-repository
  review.

### Changed

- README: installation now goes through the HACS default list instead of a
  custom repository.

---

## v0.3.0-beta3 (2026-10-16)

Adapts to a restructuring of the NIWIS API (found 2026-10-16). Between
2026-08-17 and 2026-10-16 NIWIS renamed, moved or removed several derived
quantities without notice (there is no changelog or API description), which
left the low-water class and a few statistics permanently unavailable in
v0.3.0-beta2. Details: `docs/niwis_reference.md` §7.18.

### Fixed

- **Low-water class** (all measurement types): NIWIS removed the per-station
  "… Niedrigwasserklasse aktueller Tag" quantities. The class now comes from
  NIWIS's own map-classification endpoint (one cached list per measurement
  type, shared between devices) using NIWIS's default `DYNAMISCH`
  classification. The `raw_value` attribute now carries NIWIS's enum
  (`EXTREM_NIEDRIG`, `SEHR_NIEDRIG`, `NIEDRIG`, `KEIN_NIEDRIGWASSER`,
  `KEINE_DATEN`) instead of the former German label ("extrem niedrig");
  the sensor states themselves are unchanged. Stations without current data
  (`KEINE_DATEN`) stay unavailable, as on NIWIS's own map.
- **NM7Q / NM30Q** (and their `occurred_from`/`occurred_to` attributes):
  now one request each on NIWIS's category endpoint instead of four requests
  in total; the plain value and the date range come from the same result.
- **SumD / SumV**, **days below GlW**, **depth below ground**: adjusted to the
  new NIWIS names/endpoints (`SumD`/`SumV`, `Tage unter GlW`, a plain
  parameter-less `m unter Geländeoberkante`).

### Added

- `python -m tools.niwis_contract_check`: compares what the integration
  requests with what NIWIS currently offers and exits non-zero on drift, so
  an API change like this one is noticed immediately.

---

## v0.3.0-beta2 (2026-08-09)

Completes the official NIWIS derived-quantity catalogue (43/43 quantities
now implemented or explicitly deferred/blocked with documented reasoning)
and improves discoverability of the many official-statistic sensors added
along the way.

### Added

- 18 previously-untouched NIWIS derived quantities ("Sprint 7"):
  - Historical calendar-day envelope: min/median/max discharge and median
    water level for today's exact calendar day, reference period
    1991-2020, disabled by default
  - Reference-period NQ, Median Q (discharge) and NW, Median W (water
    level), disabled by default
  - NM7Q/NM30Q "mit Datum": the date range each lowest-discharge extreme
    occurred in, exposed as `occurred_from`/`occurred_to` attributes on
    the existing NM7Q/NM30Q sensors
  - SumD/SumV: accumulated low-water days and discharge deficit volume
    over the last 30 days (discharge only), disabled by default
  - Waterway navigation indicators: below GlW, days below GlW/RWN/BWu,
    for federal waterway gauges (water level only), disabled by default
  - Groundwater depth below ground surface (Flurabstand), disabled by
    default
- A plain-language glossary (`sensor_glossary.py`), surfaced as a
  localized `description` attribute on every official NIWIS sensor, since
  their names mirror NIWIS's own hydrological abbreviations (MQ, GlW,
  ...) and Home Assistant has no per-entity tooltip mechanism
- Historical range comparison in the example dashboards' history graphs:
  discharge and water level now plot the actual value alongside NIWIS's
  calendar-day envelope (or, where NIWIS has no calendar-day min/max, the
  rolling 30-day minimum/maximum); groundwater level and spring discharge
  use the rolling 30-day minimum/maximum

### Fixed

- A naming collision between the new NQ/NW sensors and the pre-existing
  `historical_low_discharge`/`historical_low_water_level` station-metadata
  sensors, which shared the exact same translated label

### Documented

- README's "Available Sensors" table expanded to cover every sensor added
  across Sprints 1-7

## v0.3.0-beta1 (2026-08-07)

First beta release: Phase 2-6 of the technical roadmap are complete
(implemented or explicitly deferred/blocked with documented reasoning), the
project is moving from active feature development into stabilization, and
this release adds the metadata required for official HACS listing.

### Added

- Four new `%`-of-mean comparison sensors: `percent_of_mq`/`mnq` (discharge),
  `percent_of_mw`/`mnw` (water level), disabled by default
- Example Lovelace dashboards (`docs/examples/`): one view per measurement
  type plus a multi-station comparison view, in English and German
- `codeowners` in `manifest.json` (was empty)

### Changed

- Device name/model text and the config entry title (e.g. "Inkofen –
  Abfluss") now follow Home Assistant's configured instance language
  instead of always being English, via a new shared
  `custom_components/hydro_monitor/localization.py` module
- Corrected documentation: NIWIS is a nationwide German service, not
  Bavaria-only as earlier revisions of `docs/niwis_reference.md` stated

## v0.3.0-alpha4 (2026-08-07)

### Added

- Official NIWIS low-water classification sensor (`Niedrigwasserklasse`) for all four measurement types, failing independently of the primary observation
- Official static and dynamic low-water classification boundary sensors (disabled by default), with dynamic boundaries cached per calendar day
- Official NIWIS 7-day development sensor for discharge and water level, distinct from the existing locally-calculated 7-day trend
- Official historical statistics MQ, MNQ, NM7Q, NM30Q (discharge) and MW, MNW (water level), as disabled-by-default sensors
- Manual station search in the config flow: search all stations nationwide by name, not just the nearest 25
- 11 official NIWIS decile boundary sensors (P0-P100) for discharge and water level, disabled by default

### Changed

- Low-water classification sensor upgraded to a proper `SensorDeviceClass.ENUM`, now that the full 4-value label domain is confirmed
- Static and dynamic low-water boundary sensors now display 2 decimal places instead of raw floating-point precision
- `as_float()` now rejects the literal string `"NaN"` returned by NIWIS for poor-quality results

### Fixed

- Corrected the NM7Q/NM30Q historical-statistics interval: both need a flat 30-day window rather than a window matching each quantity's own name, live-verified against the real API

### Documented

- LFI (Low Flow Index) is blocked and deferred: live-tested against 5 discharge stations, all failed with NIWIS's own "cannot be calculated for this station" error
- Both NIWIS climate-indicator endpoints (low-water days, monthly mean deviations) are blocked and deferred: live-tested and confirmed to return nationwide, non-station-specific data with no reliable way to attribute a configured station to a river basin

## v0.3.0-alpha3 (2026-07-24)

### Added

- Extended NIWIS station metadata: waterbody and waterbody code (GKZ), river kilometre, catchment area, gauge zero elevation, ground elevation, elevation reference system, locality, station type, hydrogeological region and region code, operator, institution, source and licence information, historical NQ/NW values and dates
- Reproducible NIWIS discovery and inventory tooling (station catalogue inventory, field/schema analysis, sampled time-series data, data-quality statistics, derived-quantity discovery and endpoint probing)
- Comprehensive NIWIS provider technical reference (`docs/niwis_reference.md`)

### Changed

- Station metadata and changing observations now use separate entity classes (`HydroObservationSensor`, `HydroStationSensor`) for cleaner device pages
- Readable licence names, correct river-kilometre unit, improved numerical precision, stable entity unique IDs
- Only metadata actually available for a station is exposed as an entity

## v0.3.0-alpha2 (2026-07-21)

### Added

- Home Assistant Diagnostics support
- Home Assistant System Health support
- Device separation by measurement type
- Improved localization (German and English)
- Additional diagnostic entities
- Extensive unit test coverage

### Changed

- Complete code quality review
- Refactored Config Flow
- Improved type hints and documentation
- Improved mapper performance
- Improved NIWIS catalog cache handling
- Improved sensor implementation
- Improved translation handling
- Improved runtime robustness

### Fixed

- Config Flow compatibility with Home Assistant 2026.7
- Device merging when using multiple measurement types
- Various Home Assistant style and quality issues

## [0.3.0-alpha1]

### Added

- Native Home Assistant Config Flow
- Automatic station discovery using the Home Assistant location
- Provider abstraction for future hydrological data sources
- NIWIS provider implementation
- Groundwater level sensors
- Water level sensors
- River discharge sensors
- Spring discharge sensors
- 1-day trend sensor
- 7-day trend sensor
- Water level trend enum sensor
- 30-day minimum sensor
- 30-day maximum sensor
- Last observation sensor
- Measurement age sensor
- Dynamic trend icons
- Native Home Assistant diagnostics support
- Native Home Assistant system health support
- Full English and German translations
- HACS-compatible repository structure
- GitHub Actions CI
- Unit tests for:
  - Station discovery
  - Home Assistant location
  - NIWIS mapper
  - Sensor helpers
  - Diagnostics

### Changed

- Improved trend calculation for missing historical measurements
- Improved handling of invalid NIWIS placeholder values
- Improved diagnostics output
- Improved README documentation
- Improved localization using translation keys

### Fixed

- Correct handling of historical data gaps
- Correct trend calculation using previous available measurements
- Fixed measurement restoration behaviour
- Fixed translation handling for enum sensors
- Fixed sensor metadata for Home Assistant diagnostics
