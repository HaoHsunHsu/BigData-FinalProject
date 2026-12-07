# Big Data Final Project – YouBike, Weather & MRT

Historical YouBike station availability (TDX) and hourly weather observations (CWA CODiS) for Taipei, plus MRT
station and exit locations (data.taipei, OpenStreetMap).

## Project layout

```
.
├── README.md
├── pyproject.toml / uv.lock            dependencies (uv)
├── .env.example                        template for .env (TDX API key)
├── assets/
│   ├── ubike.md                        YouBike dataset: columns, keys, quirks
│   ├── weather.md                      weather dataset: columns, special values, station types
│   ├── mrt.md                          MRT dataset: sources, coverage, columns, quirks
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
│   └── weather/
│       ├── stations.csv                all CODiS stations
│       ├── <City>/<StationID>/<start>_<end>.csv.gz
│       └── raw/                        JSON responses as received
│           ├── station_list.json.gz
│           └── <City>/<StationID>/<start>_<end>.json.gz
├── notebooks/
│   ├── mrt.ipynb                       check and map the MRT files, preview distance-to-MRT features
│   ├── ubike.ipynb                     load availability + station info -> merged_df
│   └── weather.ipynb                   load station list + hourly files -> weather_df
└── scripts/
    ├── fetch_mrt.py                    download MRT locations from data.taipei and OpenStreetMap
    ├── fetch_ubike.py                  download YouBike data from TDX
    ├── fetch_weather.py                download weather data from CODiS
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

The rest of `data/` is ignored by git. Download more with the fetchers below.

## Download data

Run the scripts from the project root with the environment active. Fetch YouBike and weather data in 7-day
batches. Files that already exist are skipped, so a batch can be re-run after an error. `--overwrite` downloads
them again. The MRT data is static: fetch it once. Each run replaces its two CSVs.

```bash
# YouBike: availability + station info, 7 days per file
python scripts/fetch_ubike.py --start_day 2026-06-01 --end_day 2026-06-07 --days_per_file 7

# Weather: every Taipei station, 7 days per file (default)
python scripts/fetch_weather.py --start_day 2026-06-01 --end_day 2026-06-07

# MRT: station and exit locations (no key, no dates)
python scripts/fetch_mrt.py
```

| | YouBike (`fetch_ubike.py`) | Weather (`fetch_weather.py`) |
|---|---|---|
| Source | TDX Historical API | CODiS (`codis.cwa.gov.tw`) |
| Key needed | yes (`.env`) | no |
| Speed | 5 requests/min (free tier): about 2 min per 7 days (8 requests) | 1 request/s: about 20 s per 7 days for Taipei |
| Latest day available | yesterday (updated daily 08:00) | yesterday after 12:00, otherwise the day before |
| Other cities | `--city NewTaipei` (TDX city names) | `--city NewTaipei` (same names) |
| Options | `--api availability\|station`, `--sleep` | `--stations 466920 C0AH70`, `--days_per_file`, `--sleep` |

Run `python scripts/<script>.py --help` for all options.

**Rule for the fetchers:** they store the data as the source serves it. The CSV may be a conversion of the
response, but no value is changed, filled or decoded. Cleaning (missing-value codes, time fixes, unit or type
conversions) happens later, in the processing step.

## Look at the data

Open a notebook in `notebooks/`, select the `bda-final` kernel, and run all cells:

- `ubike.ipynb` loads availability and station info and merges them on `Date` + `StationUID` into `merged_df`.
- `weather.ipynb` loads the station list and all hourly files into `weather_df`, and shows coverage per station.
- `mrt.ipynb` loads the MRT stations and exits, checks them, maps them with the YouBike stations, and previews the
  distance-to-MRT features.

## Dataset documentation

Read these before processing. They define every column and list the codes and quirks to handle:

- [assets/ubike.md](assets/ubike.md): YouBike availability and station info
- [assets/weather.md](assets/weather.md): CODiS hourly observations, special values (`-9.8` = trace rain, ...), station types
- [assets/mrt.md](assets/mrt.md): MRT stations and exits, what each source covers, what to filter out
- [assets/figures/overview_schema.png](assets/figures/overview_schema.png): how the datasets join
- [assets/maps/taipei_stations.geojson](assets/maps/taipei_stations.geojson): map of all YouBike and weather stations

The schema figures are drawn by `python scripts/schema_graph.py` (edit the table lists in the script when a
dataset changes).

MRT data in `data/mrt/osm.csv` is © OpenStreetMap contributors, available under the
[ODbL](https://opendatacommons.org/licenses/odbl/).
