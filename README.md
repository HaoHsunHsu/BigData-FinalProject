# Big Data Final Project – YouBike

Historical YouBike station availability and station info for Taipei, from TDX.

## Project layout

```
.
├── README.md
├── pyproject.toml / uv.lock            dependencies (uv)
├── .env.example                        template for .env (TDX API key)
├── assets/
│   ├── ubike.md                        YouBike dataset: columns, keys, quirks
│   └── figures/ubike_schema.{png,pdf}  schema graph
├── data/                               downloaded data (not in git, except the sample week)
│   └── ubike/
│       ├── availability/<City>/<start>_<end>.csv.gz
│       └── station/<City>/<start>_<end>.csv.gz
├── notebooks/
│   └── ubike.ipynb                     load availability + station info -> merged_df
└── scripts/
    └── fetch_ubike.py                  download YouBike data from TDX
```

## Setup

1. Install [uv](https://docs.astral.sh/uv/), then install the dependencies and activate the environment:
   ```bash
   uv sync
   source .venv/bin/activate
   ```
2. Get a TDX API key (only needed to download data). Register at https://tdx.transportdata.tw, then create a key in
   the member centre (會員中心 → API 金鑰). Copy `.env.example` to `.env` and fill it in:
   ```
   TDX_CLIENT_ID=your-client-id
   TDX_CLIENT_SECRET=your-client-secret
   ```
   `.env` holds your secret. Keep it out of git (it is in `.gitignore`).

## Sample data

The repository includes one sample week, so the notebook runs right after cloning:

- `data/ubike/availability/Taipei/2025-11-30_2025-12-06.csv.gz` (5.6 MB)
- `data/ubike/station/Taipei/2025-11-30_2025-12-06.csv.gz` (0.7 MB)

The rest of `data/` is ignored by git. Download more with the fetcher below.

## Download data

Run from the project root with the environment active. Fetch in 7-day batches. Files that already exist are
skipped, so a batch can be re-run after an error. `--overwrite` downloads them again.

```bash
python scripts/fetch_ubike.py --start_day 2026-06-01 --end_day 2026-06-07 --days_per_file 7
```

- The free TDX tier allows 5 requests per minute, so 7 days (8 requests) take about 2 minutes.
- The latest day available is yesterday (TDX updates daily at 08:00).
- Other cities: `--city NewTaipei` (TDX city names). One dataset only: `--api availability` or `--api station`.
- Run `python scripts/fetch_ubike.py --help` for all options.

**Rule for the fetcher:** it stores the data as TDX serves it. No value is changed, filled or decoded. Cleaning
happens later, in the processing step.

## Look at the data

Open `notebooks/ubike.ipynb`, select the `bda-final` kernel, and run all cells. It loads availability and station
info and merges them on `StationUID` into `merged_df`.

## Dataset documentation

[assets/ubike.md](assets/ubike.md) defines every column and lists the codes and quirks to handle before
processing (e.g. `ServiceStatus` mixes the text `正常營運` and the code `2` = suspended).
