# Weather dataset (`data/weather/`)

Hourly surface observations from CWA's CODiS (Climate Observation Data Inquiry Service), one file per station
per 7 days. Files hold the CODiS responses **as served**: the CSV is the JSON response flattened, with every
value kept as its exact source text. Codes like `-99.5` and the `23:59` label are still there. Cleaning belongs
to the processing step.

![Weather schema](figures/weather_schema.png)

How it joins to the YouBike data: [overview](figures/overview_schema.png) and [ubike.md](ubike.md). Forecasts of
the same variables: [weather_forecast.md](weather_forecast.md).

## Fetching

```
python scripts/fetch_weather.py --start_day 2026-06-01 --end_day 2026-06-07      # 7 days per file (default)
```

- Source: `POST https://codis.cwa.gov.tw/api/station`, the same request the CODiS website
  (https://codis.cwa.gov.tw/StationData) makes. It is not a documented public API, and it needs no key.
- Every station in the city that was in service during the file's days is fetched, one request per station per file.
- CODiS adds a day by noon the next day. Ranges that end after the last complete day are not fetched.

| Path | Content |
|---|---|
| `<City>/<StationID>/<start>_<end>.csv.gz` | Hourly observations (see columns below) |
| `raw/<City>/<StationID>/<start>_<end>.json.gz` | The JSON response, byte for byte |
| `stations.csv` | All CODiS stations (every county), refreshed each run |
| `raw/station_list.json.gz` | `GET https://codis.cwa.gov.tw/api/station_list`, byte for byte |

### Station types

| ID prefix | Type | `stn_type` | Measures |
|---|---|---|---|
| `46` | Staffed CWA station (署屬有人站) | `cwb` | Full set (pressure, temperature, dew point, humidity, wind, gust, rain, rain duration, sunshine, radiation, visibility, UV, cloud, soil temperature) |
| `C0` | Automatic weather station (自動氣象站) | `auto_C0` | Pressure, temperature, humidity, wind, gust, rain |
| `C1` | Automatic rain gauge (自動雨量站) | `auto_C1` | Rain only (the other columns are present but empty) |
| `C2` (and other agr IDs) | Agricultural station (農業氣象站) | `agr` | Like staffed, without cloud; `SunshineDuration` is *global solar duration* |

The sixth character of an ID counts how often the station has moved. Taipei has 16 stations in service in
2026: 466910 鞍部, 466920 臺北, 466930 竹子湖, 10 `C0`, 2 `C1`, and C2AA10 中八仙. 鞍部, 竹子湖, C0AC40 大屯山 and
C0AH40 平等 are mountain stations (> 400 m).

![Taipei YouBike and weather stations](maps/taipei_stations.png)

Interactive version (GitHub only; VS Code's preview does not draw it): the Taipei weather stations below
(click a marker for details), and all YouBike stations too in
[maps/taipei_stations.geojson](maps/taipei_stations.geojson). Colours follow CODiS: red = staffed (46),
olive = automatic weather (C0), orange = automatic rain (C1), green = agricultural. Redraw everything with
`python scripts/station_map.py`.

<!-- station-map:start -->
```geojson
{"type": "FeatureCollection", "features": [
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.529731, 25.182586]}, "properties": {"dataset": "weather", "stationID": "466910", "name": "鞍部", "type": "staffed (46)", "altitude_m": "837.6", "since": "1937-01-01", "marker-color": "#e53e3e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.514853, 25.037658]}, "properties": {"dataset": "weather", "stationID": "466920", "name": "臺北", "type": "staffed (46)", "altitude_m": "6.3", "since": "1896-01-01", "marker-color": "#e53e3e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.544547, 25.162078]}, "properties": {"dataset": "weather", "stationID": "466930", "name": "竹子湖", "type": "staffed (46)", "altitude_m": "607.1", "since": "1937-04-07", "marker-color": "#e53e3e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.516507, 25.096356]}, "properties": {"dataset": "weather", "stationID": "C0A770", "name": "科教館", "type": "automatic weather (C0)", "altitude_m": "60", "since": "2021-12-13", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.469681, 25.109508]}, "properties": {"dataset": "weather", "stationID": "C0A980", "name": "社子", "type": "automatic weather (C0)", "altitude_m": "11", "since": "1997-09-01", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.537169, 25.117494]}, "properties": {"dataset": "weather", "stationID": "C0A9C0", "name": "天母", "type": "automatic weather (C0)", "altitude_m": "35", "since": "1997-08-16", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.57545, 25.079422]}, "properties": {"dataset": "weather", "stationID": "C0A9F0", "name": "內湖", "type": "automatic weather (C0)", "altitude_m": "35", "since": "1997-08-21", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.522408, 25.175675]}, "properties": {"dataset": "weather", "stationID": "C0AC40", "name": "大屯山", "type": "automatic weather (C0)", "altitude_m": "1079", "since": "2005-11-25", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.564597, 25.037822]}, "properties": {"dataset": "weather", "stationID": "C0AC70", "name": "信義", "type": "automatic weather (C0)", "altitude_m": "71", "since": "2009-03-31", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.575728, 25.00235]}, "properties": {"dataset": "weather", "stationID": "C0AC80", "name": "文山", "type": "automatic weather (C0)", "altitude_m": "40", "since": "2009-12-01", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.577086, 25.129142]}, "properties": {"dataset": "weather", "stationID": "C0AH40", "name": "平等", "type": "automatic weather (C0)", "altitude_m": "426", "since": "2016-06-19", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.55042, 25.04871]}, "properties": {"dataset": "weather", "stationID": "C0AH70", "name": "松山", "type": "automatic weather (C0)", "altitude_m": "34", "since": "2017-04-26", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.513139, 25.115597]}, "properties": {"dataset": "weather", "stationID": "C0AI40", "name": "石牌", "type": "automatic weather (C0)", "altitude_m": "35", "since": "2019-09-10", "marker-color": "#9c8a1e", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.469331, 25.133486]}, "properties": {"dataset": "weather", "stationID": "C1AC50", "name": "關渡", "type": "automatic rain (C1)", "altitude_m": "111", "since": "1992-02-27", "marker-color": "#dd6b20", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.619664, 25.034164]}, "properties": {"dataset": "weather", "stationID": "C1AI50", "name": "國三N016K", "type": "automatic rain (C1)", "altitude_m": "64", "since": "2021-01-26", "marker-color": "#dd6b20", "marker-size": "medium"}},
{"type": "Feature", "geometry": {"type": "Point", "coordinates": [121.49199, 25.11576]}, "properties": {"dataset": "weather", "stationID": "C2AA10", "name": "中八仙", "type": "agricultural", "altitude_m": "16", "since": "2026-03-16", "marker-color": "#38a169", "marker-size": "medium"}}
]}
```
<!-- station-map:end -->

## Hourly observations: `<City>/<StationID>/*.csv.gz`

One row per station per hour. Key: (`StationID`, `DataTime`). Column names are `<Element>_<SubKey>` from the
JSON. Every value column `X` has a flag column `Xf` next to it (see Flags). Which columns appear depends on the
station type (tags as in the figure: `all`, `46`, `C0 C1`, `C2`).

**Time.** `DataTime` is local time (+08:00, no offset written) at the **end** of the hour. Rain, rain
duration, sunshine, radiation and gust cover the hour before it. Temperature, humidity and pressure are
readings at `DataTime`. Wind speed and direction are the 10-minute mean just before `DataTime`. The last hour
of a day is labelled `HH:59` (`2026-06-30T23:59:00` = 24:00, i.e. 2026-07-01 00:00). The website shows it as
hour `24`.

| Column | Website name (zh / en) | Unit | Types | Notes |
|---|---|---|---|---|
| `StationID` | | | all | FK to `stations.csv` `stationID` |
| `DataTime` | 觀測時間 / ObsTime | local time | all | End of the hour; `23:59` = 24:00 |
| `StationPressure_Instantaneous` | 測站氣壓 / StnPres | hPa | all | |
| `SeaLevelPressure_Instantaneous` | 海平面氣壓 / SeaPres | hPa | 46 C2 | Above 762 m: geopotential height instead |
| `AirTemperature_Instantaneous` | 氣溫 / Temperature | °C | all | |
| `AirTemperature_Maximum` / `_Minimum` | | °C | C2 | Not on the website; by name, max/min in the hour (unverified) |
| `DewPointTemperature_Instantaneous` | 露點溫度 / Td dew point | °C | 46 C2 | |
| `RelativeHumidity_Instantaneous` | 相對溼度 / RH | % | all | |
| `WindSpeed_Mean` | 風速 / WS | m/s | all | 10-min mean before `DataTime` |
| `WindDirection_Mean` | 風向 / WD | degrees | all | 0 = calm (≤ 0.2 m/s), 360 = north, 999.9 = variable |
| `WindSpeed_TenMinutelyMaximum` | | m/s | 46 C2 | Not on the website; by name, highest 10-min mean in the hour (unverified) |
| `WindDirection_TenMinutelyMaximum` | | degrees | 46 C2 | Direction of the above (unverified) |
| `PeakGust_Maximum` | 最大瞬間風 / WSGust | m/s | all | Max gust in the hour before `DataTime` |
| `PeakGust_Direction` | 最大瞬間風風向 / WDGust | degrees | all | |
| `PeakGust_MaximumTime` | | local time | C0 C1 | Time of the gust |
| `Precipitation_Accumulation` | 降水量 / Precp | mm | all | Rain in the hour; `-9.8` = trace (< 0.5 mm) |
| `Precipitation_MeltFlag` | | | C0 C1 | Undocumented (0 in the data seen) |
| `PrecipitationDuration_Total` | 降水時數 / PrecpHour | h | 46 C2 | |
| `SunshineDuration_Total` | 日照時數 / SunShine | h | all | Agricultural: 全天空日射時數 (time with radiation ≥ 120 W/m²); empty at C0/C1 |
| `GlobalSolarRadiation_Accumulation` | 全天空日射量 / GloblRad | MJ/m² | all | Empty at C0/C1 |
| `Visibility_Instantaneous` | 能見度 / Visb | km | 46 C2 | Manual. Empty at staffed stations from 2026-01-01 |
| `Visibility_AutoMean` | 能見度_自動 / VisbMean Auto | km | 46 | Automatic (from 2026-01-01) |
| `UVIndex_Accumulation` | 紫外線指數 / UVI | index | 46 C2 | |
| `TotalCloudAmount_Instantaneous` | 總雲量 / Cloud Amount | 0–10 | 46 | Manual. Empty from 2026-01-01 |
| `TotalCloudAmount_SatRetrieved` | 總雲量_衛星 / Cloud Amount Sat | 0–10 | 46 | Satellite estimate (from 2026-01-01) |
| `SoilTemperatureAt{0,5,10,20,50,100}cm_Instantaneous` | 地溫 / TxSoil | °C | all | `-99.5` or empty at Taipei stations; the website never shows it for C0/C1 |
| `SoilTemperatureAt30cm_Instantaneous` | 地溫30cm / TxSoil30cm | °C | 46 C2 | |

### Special values

Numbers are kept as served. The CODiS website decodes them in `SpecialVal()`
(https://codis.cwa.gov.tw/Common/global.js); the symbols are those in `assets/codis-readme.pdf`.

| Value | Columns | Website shows | Meaning |
|---|---|---|---|
| empty (JSON `null`) | any | `--` | No observation |
| `-9.8` | precipitation, precipitation duration | `T` | Trace (< 0.5 mm) |
| `-9.5` | precipitation, precipitation duration, sunshine | `X` | Instrument fault |
| `-999.9` | precipitation duration | `/` | Unknown |
| `-9.7` | sunshine, cloud | `/` | Unknown |
| `-9.6` | sunshine | `&` | Accumulated into a later value |
| `-9.95`, `-9.97`, `-9.91` | radiation | `X` | Fault |
| `-99.5` | soil temperature | `/` | Missing |
| `999.9` | wind direction | `V` | Variable |
| any other value < −90 | any | by last digit: 1, 5, 9 → `X`; 7 → `/`; 6 → `&` | e.g. `-999.6` = accumulated later, `-99.7` = unknown, `-99.95` = fault |

Seen in our data: `-9.8` (trace rain), `-9.5` (rain duration at 竹子湖 and C2AA10), `-99.5` (soil temperature;
also all of C0AC40's temperature), `-99.7` (visibility at 竹子湖), `-99.95` (UV at C2AA10), `-999.6`
(rain at C0/C1 stations, a few hours a week).

### Flags

Each `Xf` column is empty or `0` in almost all rows. The website marks a value with `*` when its flag is > 0.
The meaning of the numbers is not documented. `PeakGust_*f` = 1, 2 or 3 occurs at C0 stations (up to ~40 hours
a week), and those gust values look normal.

## `stations.csv`

All CODiS stations (1,268), every county, with their service period. Columns as in `api/station_list`:

| Column | Meaning |
|---|---|
| `stationAttribute` | Station group: `cwb` (staffed), `auto` (C0/C1), `agr` (agricultural) |
| `stationID` | Station ID (PK). Read as `str` |
| `stationName` | Chinese name |
| `altitude` | Altitude, m |
| `longitude` / `latitude` | WGS84 decimal degrees |
| `countryName` | County / city (e.g. 臺北市). The fetcher selects stations by this |
| `address` | Address or location description |
| `area` | Region (北區, 中區, 南區, 東區) |
| `stationStartDate` / `stationEndDate` | Service period; empty end = still in service |
| `webRemark` | Remarks (moves, renamed IDs, gaps in data) |
| `extend.mainPic` | Picture, usually empty |
| `log` | Token the website uses; no meaning for analysis |

## Things to handle in processing

- Read `StationID` / `stationID` as `str` (`466920` must not become a number).
- Convert `DataTime` `HH:59` to the next full hour, and add the +08:00 offset before joining with YouBike times.
- Decode the special values (table above) before using any number. Treat `-9.8` rain as 0 or as its own category.
- Columns differ between station types. Pick the stations by the variables you need (C1: rain only; C0AC40: no temperature).
- Join to YouBike stations by nearest station in service (`stations.csv` coordinates and dates). Join to
  availability times by the hour that **ends** at `DataTime`, using only past hours for prediction features.

## Sources

- `assets/codis-readme.pdf`: CODiS observation data description (station types, symbols, wind/gust timing, 2026 changes).
- CODiS website code: column names and units from `Pages/StationData/stn-tool/stn-config.js`, special values
  from `SpecialVal()` in `Common/global.js` (https://codis.cwa.gov.tw), checked 2026-12-03.
- Observations about our data: Taipei files of 2025-11-30..12-06 and 2026-06-24..30.
