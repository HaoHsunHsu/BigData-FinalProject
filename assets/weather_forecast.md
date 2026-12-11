# Weather forecast dataset (`data/weather_forecast/`)

Hourly weather **forecasts** for the Taipei YouBike area, one file per model run: what the ECMWF IFS model
predicted, as issued, for the 24 hours after each run started. This is the *forecast* layer of the weather
features. What was *observed* is in [weather.md](weather.md) (CODiS). Files hold the API responses **as served**.
Choosing the run that was available at a prediction time, matching points to YouBike stations and unit
conversion belong to processing.

How it relates to the other data: [weather.md](weather.md), [ubike.md](ubike.md) and
[overview](figures/overview_schema.png).

## Why forecasts, and which ones

At inference time the weather after *t* is unknown. Only a forecast is. The model must therefore be trained
on forecasts **as they were available at each *t***, not on later observations and not on forecasts published
after *t*.

- **Source:** Open-Meteo [Single Runs API](https://open-meteo.com/en/docs/single-runs-api), model `ecmwf_ifs`
  (ECMWF IFS HRES, about 9 km). Each run is kept complete, "unmodified". The same model is available live
  (Single Runs API or the forecast API with `models=ecmwf_ifs`), so training and the demo use one source.
- **Archive:** runs at 00/06/12/18 UTC from **2024-03-14** ([Open-Meteo](https://openmeteo.substack.com/p/single-runs-api)).
  The other models offered (JMA MSM, GFS, ICON, CMA, ECMWF 0.25°) only have single runs from 2026.
- **Not the Historical Forecast API:** it stitches each run's first hours into one series. A value can come
  from a run that started *after* *t*, or was published hours after the hour it forecasts, so it would leak
  information that a live system never has.
- **Model choice:** checked against CODiS at 11 Taipei stations (rain hour = at least 0.5 mm observed).
  JMA MSM missed the winter drizzle almost completely, and ECMWF IFS was the best or close to the best in both seasons:

| Model | Winter week 2025-11-30..12-06: hit rate, forecast total vs 77 mm observed | June 2026, 2 weeks: hit rate, CSI | Temp MAE winter / June |
|---|---|---|---|
| JMA MSM | 0.00, 1.4 mm | 0.64, 0.45 | 1.26 / 1.32 °C |
| **ECMWF IFS** | 0.25, 152 mm | 0.70, **0.50** | 1.30 / 1.09 °C |
| GFS | 0.08, 82 mm | 0.72, 0.49 | 0.99 / 1.07 °C |
| ICON | 0.00, 20 mm | 0.57, 0.43 | 0.96 / 0.93 °C |

Three weeks is little evidence: it rules out JMA MSM, but report weather results by season.

## Fetching

```
python scripts/fetch_weather_forecast.py --start_day 2025-11-29 --end_day 2026-12-08
```

- No key. Free API: non-commercial, CC BY 4.0, **10,000 calls/day, 5,000/hour, 600/minute** per IP
  ([terms](https://open-meteo.com/en/terms)). A request costs about one call per point (20 points = about 20 calls).
- The script waits 15 s between requests and stops after 450 requests (about 2 hours, under the daily limit).
  Run the same command again the next day: existing files are skipped. A year of runs (about 1,500) takes about 4 days.
- Runs not published yet (start + 6 h 12 min in the future) and runs not in the archive are skipped.
- `--runs`, `--forecast_hours`, `--variables`, `--bbox`, `--step`: see `--help`.

| Path | Content |
|---|---|
| `ecmwf_ifs/<YYYY-MM>/<run>.csv.gz` | One run: 20 points × 24 hours = 480 rows (columns below). `<run>` = run start in UTC, e.g. `2026-08-10T00Z` |
| `raw/ecmwf_ifs/<YYYY-MM>/<run>.json.gz` | The API response, byte for byte (a list, one object per point, with `hourly_units`) |

Fetched: runs 2025-11-29T00Z .. 2026-11-29T18Z, 1,463 of 1,464 runs, about 12 MB in total (CSV). One run is
not in Open-Meteo's archive: **2026-06-10T12Z** (the API answers "not available"; re-fetching does not help).
For those hours the run-choice rules below fall back to the 06Z run of the same day.

## Columns

One row per requested point per forecast hour. Key: (`run_utc`, `requested_latitude`, `requested_longitude`, `time`).
Numbers keep their exact source text. Empty = JSON `null`.

| Column | Unit | Meaning |
|---|---|---|
| `run_utc` | UTC | Run start (initialisation), e.g. `2026-08-10T00:00`. The only UTC column |
| `requested_latitude`, `requested_longitude` | degrees | The grid point the script asked for |
| `latitude`, `longitude` | degrees | The model cell Open-Meteo answered with (float32 text such as `24.920912`) |
| `elevation` | m | Elevation of the **requested** point, used by Open-Meteo to adjust temperature |
| `time` | Asia/Taipei, no offset | Forecast hour. For sums and maxima, the **end** of the hour (like CODiS `DataTime`) |
| `temperature_2m` | °C | At `time` |
| `apparent_temperature` | °C | Felt temperature (temperature, humidity, wind) |
| `relative_humidity_2m` | % | At `time` |
| `precipitation` | mm | Sum over the hour ending at `time` (rain + showers) |
| `showers` | mm | Convective part of `precipitation` (rain = precipitation − showers) |
| `weather_code` | WMO code | Hour summary: 0–3 clear to overcast, 45 fog, 51–55 drizzle, 61–65 rain, 80–82 showers, 95 thunderstorm |
| `cloud_cover` | % | Total cloud cover |
| `wind_speed_10m` | **km/h** | 10 m wind (CODiS: m/s; divide by 3.6) |
| `wind_gusts_10m` | km/h | Maximum gust in the hour ending at `time` |
| `visibility` | m | |

In the **first hour of every run** (`time` = run start), `precipitation`, `showers`, `weather_code` and
`wind_gusts_10m` are empty: they cover the hour before the run started. No other cell is empty in the fetched runs.

### Grid points

The 20 requested points form a 5 × 4 grid (24.95–25.15 N every 0.05°, 121.4375–121.625 E every 0.0625°) over
the YouBike area. ECMWF cells are about 9 km, so they fall into **10 model cells**. Within one cell,
precipitation, showers, wind, cloud cover and visibility are identical. Temperature and humidity differ, because
Open-Meteo adjusts them to each requested point's elevation (1 m at 25.0, 121.4375; 526 m at 25.15, 121.5625).

## Which run is available at time *t*

A run starts at 00/06/12/18 UTC (08:00, 14:00, 20:00, 02:00 Taipei) and is published later. ECMWF's real-time
dissemination of the hourly steps 0–90 runs from **05:45 to 06:12 after the run start**
([ECMWF dissemination schedule](https://confluence.ecmwf.int/spaces/DAC/pages/272310483/Dissemination+schedule)),
and Open-Meteo states it redistributes the 9 km IFS "without any additional delay"
([Open-Meteo, 2025-10-01](https://openmeteo.substack.com/p/ecmwf-transitions-to-open-data)). ECMWF's own free 9 km
open data, open since 2026-10-20, comes 2 h after its 0.25° data ([ECMWF open data](https://www.ecmwf.int/en/forecasts/datasets/open-data)).

| Scenario | Run used at *t* | Age of the forecast |
|---|---|---|
| **Zero latency (main)**: we assume forecasts are available as soon as the run starts | newest run with `run_utc` ≤ *t* | 0–6 h |
| **Realistic (sensitivity check)** | newest run with `run_utc` + 6 h 12 min ≤ *t* | about 6–12 h |

Then take that run's forecast for the hour that contains the target time *t* + *h*.

Example: *t* = 2026-06-05 08:40 Taipei (00:40 UTC), *h* = +30 min, target 09:10. Zero latency uses the 00 UTC run
(started 08:00 Taipei). Realistic uses the 18 UTC run (started 02:00, published about 08:12). The hour containing
09:10 is 09:00–10:00, so use `precipitation` and `showers` at `time` = 10:00, and temperature or wind at 09:00 and
10:00 (or interpolate).

The zero-latency assumption uses no information from after *t*. State it in the report, and report the
realistic case too.

## Things to handle in processing

- Convert `run_utc` to Taipei time (+8 h) before comparing with `time` or with YouBike / CODiS times.
- Every forecast hour appears in several runs (one run covers 24 h; runs come every 6 h). Select one run per *t*
  with the rule above. Never take the "latest value" per hour across files, because that is the newest run, not the available one.
- Match each YouBike station to its nearest **requested** point (`requested_latitude/longitude`), not to the model
  cell, so that temperature is adjusted to a nearby elevation. Points on Yangmingshan (25.15 N, up to 526 m) are much
  cooler than the city.
- Units: wind km/h vs CODiS m/s. Precipitation is hourly like CODiS, but CODiS writes trace rain as `-9.8`.
- The first hour of each run has empty precipitation and gusts. With either rule the first hour is never needed
  (the target hour ends at least *h* after *t* ≥ run start), but check it.
- ECMWF IFS overestimates light rain amounts (152 mm forecast vs 77 mm observed in the winter week). A rain/no-rain
  flag or a threshold tuned on training data may work better than raw millimetres.

## Sources

- Open-Meteo Single Runs API ([docs](https://open-meteo.com/en/docs/single-runs-api), [announcement](https://openmeteo.substack.com/p/single-runs-api)), [licence](https://open-meteo.com/en/licence), [terms](https://open-meteo.com/en/terms), checked 2026-12-10.
- ECMWF [dissemination schedule](https://confluence.ecmwf.int/spaces/DAC/pages/272310483/Dissemination+schedule), [open data](https://www.ecmwf.int/en/forecasts/datasets/open-data), [press release 2026-10-20](https://www.ecmwf.int/node/38408).
- Model comparison and data checks: CODiS weeks 2025-11-30..12-06 and 2026-06-01..14, fetched runs 2026-08-10..11-29.

Data © Open-Meteo.com, CC BY 4.0. Model data: ECMWF IFS.
