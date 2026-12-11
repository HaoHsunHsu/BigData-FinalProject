# Big Data Final Project – YouBike, Weather, Forecasts & MRT

Historical YouBike station availability (TDX), hourly weather observations (CWA CODiS) and archived hourly weather
forecasts (ECMWF IFS via Open-Meteo) for Taipei, plus MRT station and exit locations (data.taipei, OpenStreetMap)
and school locations (OpenStreetMap, data.taipei). `scripts/process_data.py` turns them into five Parquet files for
feature engineering ([assets/processed.md](assets/processed.md)).

## Project layout

```
.
├── README.md
├── pyproject.toml / uv.lock            dependencies (uv)
├── .env.example                        template for .env (TDX API key)
├── assets/
│   ├── ubike.md                        YouBike dataset: columns, keys, quirks
│   ├── weather.md                      weather dataset: columns, special values, station types
│   ├── weather_forecast.md             forecast dataset: model choice, columns, which run is available at t
│   ├── mrt.md                          MRT dataset: sources, coverage, columns, quirks
│   ├── processed.md                    the five processed Parquet files: columns, joins, what was decoded
│   ├── codis-readme.pdf                CODiS observation data description (official)
│   ├── figures/                        schema graphs (ubike, weather, mrt, overview) .png/.pdf
│   └── maps/                           station maps: PNG + GeoJSON (interactive on GitHub)
├── data/                               downloaded data (not in git, except the samples below)
│   ├── ubike/
│   │   ├── availability/<City>/<start>_<end>.csv.gz
│   │   └── station/<City>/<start>_<end>.csv.gz
│   ├── mrt/
│   │   ├── trtc_exits.csv              Taipei Metro and Circular line exits
│   │   ├── osm.csv                     stations and entrances of all MRT systems
│   │   └── raw/                        downloads as received, per fetch date
│   ├── weather/
│   │   ├── stations.csv                all CODiS stations
│   │   ├── <City>/<StationID>/<start>_<end>.csv.gz
│   │   └── raw/                        JSON responses as received
│   │       ├── station_list.json.gz
│   │       └── <City>/<StationID>/<start>_<end>.json.gz
│   ├── weather_forecast/
│   │   ├── ecmwf_ifs/<YYYY-MM>/<run>.csv.gz      one model run (e.g. 2026-08-10T00Z): 20 points x 24 h
│   │   └── raw/ecmwf_ifs/<YYYY-MM>/<run>.json.gz JSON responses as received
│   ├── school/
│   │   ├── osm.csv                     OSM schools and universities (tags; outlines in raw/)
│   │   ├── taipei_codes.csv            official Taipei school list with levels
│   │   └── raw/                        downloads as received, per fetch date
│   └── processed/                      output of process_data.py (see assets/processed.md)
│       ├── bike_availability/<first>_<last>.parquet   one file per week
│       ├── bike_station.parquet
│       ├── mrt_station.parquet
│       ├── weather.parquet
│       └── weather_forecast.parquet
├── notebooks/
│   ├── mrt.ipynb                       check and map the MRT files, preview distance-to-MRT features
│   ├── ubike.ipynb                     load availability + station info -> merged_df
│   ├── weather.ipynb                   load station list + hourly files -> weather_df
│   └── weather_forecast.ipynb          load forecast runs, pick the run available at t, compare with CODiS
└── scripts/
    ├── fetch_mrt.py                    download MRT locations from data.taipei and OpenStreetMap
    ├── fetch_school.py                 download school locations (OSM) and the Taipei school list
    ├── fetch_ubike.py                  download YouBike data from TDX
    ├── fetch_weather.py                download weather data from CODiS
    ├── fetch_weather_forecast.py       download ECMWF IFS forecast runs from Open-Meteo
    ├── process_data.py                 build data/processed/ from the downloads
    ├── schema_graph.py                 draw assets/figures/*_schema.{png,pdf}
    └── station_map.py                  draw assets/maps/ (PNG, GeoJSON) and the map in weather.md
```

## Setup

1. Install [uv](https://docs.astral.sh/uv/), then install the dependencies and activate the environment:
   ```bash
   uv sync
   source .venv/bin/activate
   ```
2. Get a TDX API key, needed for the YouBike data only. Register at https://tdx.transportdata.tw, then create a key in
   the member centre (會員中心 → API 金鑰). Copy `.env.example` to `.env` and fill it in:
   ```
   TDX_CLIENT_ID=your-client-id
   TDX_CLIENT_SECRET=your-client-secret
   ```
   `.env` holds your secret. Keep it out of git (it is in `.gitignore`).

## Sample data

The repository includes one sample week (2025-11-30 to 2025-12-06, Taipei) of YouBike and weather data, and the MRT
snapshot of 2026-12-04, so the notebooks run right after cloning:

- `data/ubike/availability/Taipei/2025-11-30_2025-12-06.csv.gz` (5.6 MB)
- `data/ubike/station/Taipei/2025-11-30_2025-12-06.csv.gz` (0.7 MB)
- `data/weather/Taipei/<StationID>/2025-11-30_2025-12-06.csv.gz` for 15 stations, with their raw JSON, plus
  `data/weather/stations.csv` (< 1 MB in total)
- `data/mrt/trtc_exits.csv` and `data/mrt/osm.csv` (0.2 MB in total)
- `data/school/osm.csv` and `data/school/taipei_codes.csv`, snapshot of 2026-12-10, with their raw downloads

The forecast runs and `data/processed/` are not included (`weather_forecast.ipynb` needs the runs): fetch and
build them as below, or get the processed files from the team. The rest of `data/` is ignored by git.

## Download data

Run the scripts from the project root with the environment active. Fetch YouBike and weather data in 7-day
batches. Files that already exist are skipped, so a batch can be re-run after an error. `--overwrite` downloads
them again. The MRT and school data are static: fetch them once. Each run replaces its two CSVs. Forecast runs are rate-limited:
one session fetches about 450 runs (about 2 hours), then run the same command again the next day to continue.

```bash
# YouBike: availability + station info, 7 days per file
python scripts/fetch_ubike.py --start_day 2026-06-01 --end_day 2026-06-07 --days_per_file 7

# Weather: every Taipei station, 7 days per file (default)
python scripts/fetch_weather.py --start_day 2026-06-01 --end_day 2026-06-07

# Weather forecasts: every ECMWF IFS run (00/06/12/18 UTC) in the range, one file per run
python scripts/fetch_weather_forecast.py --start_day 2025-11-29 --end_day 2026-12-08

# MRT: station and exit locations (no key, no dates)
python scripts/fetch_mrt.py

# Schools: OSM locations and campus outlines + official Taipei school list (no key, no dates)
python scripts/fetch_school.py
```

| | YouBike (`fetch_ubike.py`) | Weather (`fetch_weather.py`) | Forecast (`fetch_weather_forecast.py`) |
|---|---|---|---|
| Source | TDX Historical API | CODiS (`codis.cwa.gov.tw`) | Open-Meteo Single Runs API, ECMWF IFS 9 km |
| Key needed | yes (`.env`) | no | no |
| Speed | 5 requests/min (free tier): about 2 min per 7 days (8 requests) | 1 request/s: about 20 s per 7 days for Taipei | 1 request per run every 15 s, at most 450 per session (free limit 10,000 calls/day): about 4 days for a year |
| Range available | Taipei from 2023-12/2024-01, up to yesterday (updated daily 08:00) | up to yesterday after 12:00, otherwise the day before | runs from 2024-03-14, up to the latest published run (about 6 h after its start) |
| Other cities | `--city NewTaipei` (TDX city names) | `--city NewTaipei` (same names) | `--bbox S W N E` (default: Taipei YouBike area) |
| Options | `--api availability\|station`, `--sleep` | `--stations 466920 C0AH70`, `--days_per_file`, `--sleep` | `--runs`, `--forecast_hours`, `--variables`, `--max_requests` |

Run `python scripts/<script>.py --help` for all options.

**Rule for the fetchers:** they store the data as the source serves it. The CSV may be a conversion of the
response, but no value is changed, filled or decoded. Cleaning (missing-value codes, time fixes, unit or type
conversions) happens later, in the processing step.

## Process the data

`scripts/process_data.py` builds the five files in `data/processed/` from the downloads, for the bike period
2025-11-30 .. 2026-11-29. It types the columns, decodes the documented special codes and links the tables
(nearest MRT exit, school, weather station and forecast point for each bike station). Nothing is filled or
resampled; feature engineering starts from these files.

```bash
python scripts/process_data.py                                    # all five
python scripts/process_data.py --outputs weather weather_forecast  # some of them
python scripts/process_data.py --limit 2 --out_dir /tmp/test       # quick test on the first files
```

| File | One row per | Rows |
|---|---|---|
| `bike_availability/` | availability record, + `day_of_week` (0 = Sunday); one file per week | 297 M |
| `bike_station.parquet` | station version (+ nearest MRT exit, schools by level, weather station, forecast point) | 2,044 |
| `mrt_station.parquet` | MRT exit or entrance | 459 |
| `weather.parquet` | weather station and hour (466920 + 8 low-altitude C0 stations), decoded | 78,840 |
| `weather_forecast.parquet` | forecast run, grid point and forecast hour (+ `run_time`, `lead_h`) | 702,240 |

Building everything takes about 5 minutes and up to 8 GB of memory (the weekly bike files).
`bike_station` reads `mrt_station.parquet`, so build `mrt_station` first (the default order does). A week of the
every-minute bike data needs about 4 GB to load: read a few weeks at a time. See
[assets/processed.md](assets/processed.md) for every column and how the files join.

## Look at the data

Open a notebook in `notebooks/`, select the `bda-final` kernel, and run all cells:

- `ubike.ipynb` loads availability and station info and merges them on `Date` + `StationUID` into `merged_df`.
- `weather.ipynb` loads the station list and all hourly files into `weather_df`, and shows coverage per station.
- `weather_forecast.ipynb` loads all forecast runs, shows the grid points, builds the forecast "available at
  time t" (`forecast_at`, zero latency and realistic delay), and compares forecasts with CODiS by lead time
  (needs CODiS files for the forecast period).
- `mrt.ipynb` loads the MRT stations and exits, checks them, maps them with the YouBike stations, and previews the
  distance-to-MRT features.

## Dataset documentation

Read these before processing. They define every column and list the codes and quirks to handle:

- [assets/ubike.md](assets/ubike.md): YouBike availability and station info
- [assets/weather.md](assets/weather.md): CODiS hourly observations, special values (`-9.8` = trace rain, ...), station types
- [assets/weather_forecast.md](assets/weather_forecast.md): forecast runs, why ECMWF IFS, which run is available at
  prediction time t (zero latency vs realistic delay)
- [assets/mrt.md](assets/mrt.md): MRT stations and exits, what each source covers, what to filter out
- [assets/processed.md](assets/processed.md): the processed Parquet files, how they join, what was decoded
- [assets/figures/overview_schema.png](assets/figures/overview_schema.png): how the datasets join
- [assets/maps/taipei_stations.geojson](assets/maps/taipei_stations.geojson): map of all YouBike and weather stations

The schema figures are drawn by `python scripts/schema_graph.py` (edit the table lists in the script when a
dataset changes).

MRT data in `data/mrt/osm.csv` and school data in `data/school/osm.csv` are © OpenStreetMap contributors, available under the
[ODbL](https://opendatacommons.org/licenses/odbl/). Forecast data is © Open-Meteo.com, available under
[CC BY 4.0](https://open-meteo.com/en/licence) (model data: ECMWF IFS).
