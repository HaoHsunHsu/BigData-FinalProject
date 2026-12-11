# Processed data

The five Parquet files in `data/processed/` are the inputs for feature engineering. They cover the bike period
**2025-11-30 .. 2026-11-29** (Taipei) and are built from the raw downloads by

```bash
python scripts/process_data.py                          # all five (bike_station needs mrt_station first)
python scripts/process_data.py --outputs weather        # one output
```

The raw files are never changed. Processing only types columns, decodes documented special codes, links tables and
adds the few columns listed below; nothing is filled, smoothed or resampled. Column names are those of the source,
so the dataset docs ([ubike.md](ubike.md), [weather.md](weather.md), [weather_forecast.md](weather_forecast.md),
[mrt.md](mrt.md)) still describe every column. Added columns are in `snake_case`.

| File | Rows | Size | One row per |
|---|---|---|---|
| `bike_availability/` (53 weekly files) | 297,205,020 | 1.4 GB | availability record (station, report time) |
| `bike_station.parquet` | 2,044 | 0.2 MB | station version (1,828 stations) |
| `mrt_station.parquet` | 459 | < 0.1 MB | MRT exit or entrance (169 stations) |
| `weather.parquet` | 78,840 | 1.1 MB | weather station and hour (9 stations × 8,760 h) |
| `weather_forecast.parquet` | 702,240 | 3.7 MB | forecast run, grid point and forecast hour |

All timestamps are time-zone aware: `Asia/Taipei`, except `weather_forecast.run_utc` (UTC).

## What is known at time *t*

A prediction made at time *t* may only use data that could have been obtained before *t*. The files keep the whole
year side by side and do **not** enforce this: every row is there, whether or not it was known at *t*. The facts
below say when each piece of data became available; how to use them (which margin, which columns) is up to each
team.

| Data | Available from | Notes |
|---|---|---|
| `bike_availability` record | `SrcUpdateTime` at the operator, `UpdateTime` at TDX | `UpdateTime` − `SrcUpdateTime`: median 34 s (Dec 2025) / 53 s (Oct 2026), 99 % within about 1 min, a few up to hours. A record counts as known at *t* only if its time (by whichever of the two you choose) is ≤ *t*. Targets at *t* + 15/30/60 min are future records |
| `day_of_week` | always | derived from the record's own time |
| `bike_station` version | its `valid_from` date | TDX serves station info per day. `valid_to`, later versions and stations that open after *t* are future information (e.g. a capacity change on a later date) |
| `mrt_station`, school columns of `bike_station` | snapshots of 2026-12-04 (MRT) and 2026-12-10 (schools) | taken after the bike period; they describe the network and schools as of December 2026 and are used for the whole year. No opening dates are recorded |
| `weather` row | its `time` at the earliest (end of the hour it covers) | the observation describes the hour before `time`. CWA's real-time publication delay is not recorded in this data. A `-999.6` hour (missing) has its rain counted into a later hour's value |
| `weather_forecast` run | `run_time` + **6 h 12 min** | ECMWF's publication time ([weather_forecast.md](weather_forecast.md)). A run whose `run_time` ≤ *t* but is not yet published at *t* was not obtainable at *t*; `weather_forecast.md` calls using it the "zero latency" assumption |
| `is_holiday` (not added yet) | in advance | the government publishes the yearly calendar beforehand |

Processing added no information across time: no filling, smoothing, scaling or statistics over the year. Code
decoding looks only at each value, and duplicate removal drops only exact copies of a row. The one exception is
`bike_station`: grouping days into versions gives each version a `valid_to` (see the table).

## How the files join

| From | To | Key |
|---|---|---|
| `bike_availability` | `bike_station` | `StationUID`, and the Taipei date of `SrcUpdateTime` between `valid_from` and `valid_to` (see below) |
| `bike_station` | `mrt_station` | `mrt_station_name` = `station_name` (`mrt_exit_name` = `exit_name`) |
| `bike_station` | `weather` | `weather_station_id` = `StationID` |
| `bike_station` | `weather_forecast` | (`forecast_lat`, `forecast_lon`) = (`requested_latitude`, `requested_longitude`) |
| `bike_availability` | `weather` | a record at time *t* may use the rows with `time` ≤ *t* (`time` is the end of the hour) |
| `bike_availability` | `weather_forecast` | the run available at *t*, then the row whose `time` is the end of the target hour (see below) |

## `bike_availability/`

Every TDX availability record, one file per week (Sunday to Saturday, Taipei time):
`bike_availability/<first date>_<last date>.parquet`, named by the dates the file holds (the first and last weeks
are partial: `2025-11-30_2025-12-06` .. `2026-11-29_2026-11-29`).

| Column | Type | Note |
|---|---|---|
| `StationUID`, `StationID`, `ServiceStatus`, `ServiceType` | string | as served |
| `AvailableRentBikes`, `AvailableReturnBikes`, `GeneralBikes`, `ElectricBikes` | int16 | as served |
| `SrcUpdateTime`, `UpdateTime` | timestamp Asia/Taipei | as served (+08:00) |
| `day_of_week` | int8 | **added**: 0 = Sunday, 1 = Monday … 6 = Saturday, of `SrcUpdateTime` |

- Rows are sorted by `StationUID`, `SrcUpdateTime` within each part of a week.
- 1,681,661 exact duplicate rows were dropped: all of 2026-10-14 was served twice. Nothing else is removed.
- `ServiceStatus` is kept as served: TDX's code (`2`, …) in early files, text (`停止營運`, …) later.
- **Memory:** a week of the every-minute data (from 2026-08-31) is about 18 M rows, about 2 GB as a DataFrame and
  4 GB peak while loading; a whole month needs about 18 GB. Load a few weeks at a time, or only the columns you need:
  ```python
  pd.read_parquet(["data/processed/bike_availability/2026-10-18_2026-10-24.parquet",
                   "data/processed/bike_availability/2026-10-25_2026-10-31.parquet"],
                  columns=["StationUID", "SrcUpdateTime", "AvailableRentBikes", "day_of_week"])
  ```
- The number of records per station and day changes a lot during the year, without any TDX notice. Resample to a
  fixed time step before computing history features.

## `bike_station.parquet`

One row per **station version**: a station gets a new row whenever any of its attributes (name, address,
position, capacity) changes. 124 stations open during the year, 2 close, 167 change capacity, 17 move (10 by more
than 50 m) and 10 are renamed. All distances are computed for each version's own position.

| Column | Type | Note |
|---|---|---|
| `StationUID`, `StationID`, `StationNameZh_tw`, `StationNameEn`, `StationAddressZh_tw` | string | TDX, as served |
| `PositionLat`, `PositionLon` | float | TDX, as served |
| `BikesCapacity` | int16 | TDX. `AvailableRentBikes + AvailableReturnBikes` never exceeds it (capacity 99 is real) |
| `valid_from`, `valid_to` | date | **added**: first and last day this version was served (inclusive) |
| `mrt_station_name`, `mrt_exit_name` | string | nearest MRT exit (`mrt_station`); exit empty when the station has no exit data |
| `mrt_distance_m` | float | straight-line metres to that exit |
| `mrt_stations_500m` | int16 | distinct MRT stations with an exit within 500 m |
| `<level>_name` | string | nearest school of that level |
| `<level>_distance_m` | float | metres to its campus **boundary**, 0 inside the campus |
| `in_<level>` | bool | the bike station is inside that campus |
| `<level>_area_m2` | float | campus area; empty when OSM maps the school as a point |
| `school_level`, `school_name`, `school_distance_m` | | the nearest school of any level |
| `weather_station_id`, `weather_station_name`, `weather_distance_m` | | nearest of the 9 stations in `weather` |
| `forecast_lat`, `forecast_lon`, `forecast_distance_m` | float | nearest grid point of `weather_forecast` |

`<level>` is one of `university`, `high_school`, `junior_high`, `elementary`, `special` (special education).

**Joining a record to its version.** Take the version of the same `StationUID` whose `valid_from` .. `valid_to`
contains the record's Taipei date. The station file of 2026-11-18 is missing from TDX, and one station is absent
for 56 days, so a few dates fall between two versions; use the latest version with `valid_from` ≤ date
(`pd.merge_asof(..., by="StationUID", direction="backward")` on the date) to cover them.

**Schools.** Locations and campus outlines are OpenStreetMap (`data/school/osm.csv`, `amenity=school`,
`university`, `college`; no kindergartens). Levels:

- Taipei schools take their levels from the official list of the Taipei Department of Education
  (`data/school/taipei_codes.csv`, 學層別), matched by name. A school teaching several levels (e.g. a 高中 with a
  國中部) counts for each of them.
- Other schools (New Taipei, universities) get their levels from their names: 國小 → elementary, 國中 → junior
  high, 高中 / 高工 / 高商 / 女中 … → high school, 完全中學 / 附中 → junior and senior high, 大學 / 學院 / 專科
  → university, 啟明 / 啟聰 / 特教 → special; international schools count for all three K-12 levels.
- Research institutes, farms, training centres and community colleges are not schools here and are left out.

Medians over all versions: MRT exit 435 m, nearest school 151 m, weather station 1.8 km, forecast point 2.4 km.

## `mrt_station.parquet`

One row per exit or entrance; the station columns repeat on each of its rows. 169 stations.

| Column | Note |
|---|---|
| `station_name`, `station_name_en` | merged by name: a transfer station is one station |
| `station_refs`, `lines`, `network` | station codes (`G14;R11` at 中山), line letters, operators, `;` between several |
| `station_lat`, `station_lon` | station point (mean of its OSM points) |
| `exit_name`, `exit_lat`, `exit_lon` | the exit; distances to MRT use these |
| `accessible` | bool, accessible exit (empty if unknown) |
| `source` | `trtc` (official Taipei Metro and Circular line exits, 390 rows), `osm_entrance` (other systems, 43), `osm_station` (26: stations with no exit data, the station point stands in) |

The airport Skytrain is not MRT and is left out. OSM entrances more than 500 m from any station and emergency
exits are dropped. OSM's `桃園捷運` is written `桃園機場捷運` (the same line A as data.taipei).

## `weather.parquet`

CODiS hourly observations for **466920 臺北** and the 8 C0 stations in Taipei that are in service and at most 400 m
high (C0A770 科教館, C0A980 社子, C0A9C0 天母, C0A9F0 內湖, C0AC70 信義, C0AC80 文山, C0AH70 松山, C0AI40 石牌).
Every station has all 8,760 hours. Every CODiS column is kept under its own name except the flag columns
(`…f`, undocumented); see [weather.md](weather.md) for units and meaning.

| Added column | Type | Note |
|---|---|---|
| `time` | timestamp Asia/Taipei | **end** of the hour; `DataTime` `23:59` becomes the next day's `00:00` |
| `precipitation_trace` | bool | `Precipitation_Accumulation` was `-9.8` (trace, under 0.5 mm) |

Special codes are decoded as the CODiS website does:

| Code | Columns | Becomes | Rows |
|---|---|---|---|
| `-9.8` trace | precipitation, precipitation duration | 0 (and `precipitation_trace` = true) | 896 |
| `-999.6` accumulated into a later hour | precipitation (C0 stations) | missing | 1,765 |
| `-9995`, `-9991` fault | relative humidity | missing | 621 |
| `-99.5` missing | air temperature, soil temperatures | missing | 86 (temperature) |
| `-9.5` fault | precipitation duration | missing | 31 |
| `999.9` variable | wind direction | missing | 5 |
| any other value below −90 | any | missing | |

Things to know:

- **C0 stations measure less.** Pressure at sea level, dew point, the 10-minute maximum wind, precipitation
  duration, sunshine, radiation, visibility, UV and cloud exist only at 466920, so they are empty in the C0 rows. Use
  466920 as the city-wide value for those.
- **Columns that are empty all year:** `Visibility_Instantaneous` and `TotalCloudAmount_Instantaneous` (manual
  observations, stopped on 2026-01-01) and the seven soil temperatures. They are kept so nothing is hidden. From
  2026-01-01, 466920 has `Visibility_AutoMean` (automatic) and `TotalCloudAmount_SatRetrieved` (satellite) instead.
- `DataTime` and `PeakGust_MaximumTime` are kept as served text. Units are as served (wind in m/s).
- No gaps are filled. If a station's value is missing, the agreed fallback (next nearest station, then 466920) is
  done at feature time.

## `weather_forecast.parquet`

Every ECMWF IFS run (00, 06, 12, 18 UTC) from **2025-11-29 00Z to 2026-11-29 18Z**, at the 20 grid points, for
the first 24 hours of each run. Original column names and values (see [weather_forecast.md](weather_forecast.md)),
typed:

| Column | Type | Note |
|---|---|---|
| `run_utc` | timestamp UTC | run start |
| `requested_latitude`, `requested_longitude` | float | the grid point; key to `bike_station.forecast_lat` / `forecast_lon` |
| `latitude`, `longitude`, `elevation` | float | the model cell Open-Meteo used |
| `time` | timestamp Asia/Taipei | forecast hour; accumulations (precipitation, showers) cover the hour before it |
| `temperature_2m` … `visibility` | | the 10 variables, units as served (wind in **km/h**, visibility in m) |
| `run_time` | timestamp Asia/Taipei | **added**: `run_utc` in Taipei time, comparable with `time` and the bike timestamps |
| `lead_h` | int8 | **added**: hours from `run_time` to `time`, 0 .. 23 |

- **Choosing the run at prediction time *t*** (rules from [weather_forecast.md](weather_forecast.md)):
  - zero latency: the newest run with `run_time` ≤ *t*;
  - realistic: the newest run with `run_time` + **6 h 12 min** ≤ *t* (ECMWF's publication time).

  Then take, for the target time *t* + *h*, the row whose `time` is the end of that hour.
- **One run is missing:** 2026-06-10 12Z is not in Open-Meteo's archive. Both rules then fall back to the 06Z
  run of that day, which still covers those hours.
- At `lead_h` 0, `precipitation`, `showers`, `weather_code` and `wind_gusts_10m` are empty (they describe the hour
  before the run). Neither rule uses lead 0 for a future hour. `weather_code` is stored as a float because of
  these empty values; its values are whole WMO codes.
- The first run is the day before the bike period, so the first hours of 2025-11-30 have a run available.

## Not included yet

- `is_holiday` (Taiwan's public holidays and make-up workdays) for `bike_availability`: needs the government
  calendar, to be added.

## Sources and licences

YouBike: TDX. Weather: CWA CODiS. Forecast: © Open-Meteo.com, [CC BY 4.0](https://open-meteo.com/en/licence)
(model data ECMWF IFS). MRT exits: data.taipei. MRT stations and entrances, school locations and campus outlines:
© OpenStreetMap contributors, [ODbL](https://opendatacommons.org/licenses/odbl/). Official Taipei school list:
data.taipei 臺北市各級學校代碼 (Taipei Department of Education).
