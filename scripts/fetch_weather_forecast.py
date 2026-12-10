"""Fetch archived weather forecast runs (Open-Meteo Single Runs API, ECMWF IFS) into data/weather_forecast/.

Examples:
    python scripts/fetch_weather_forecast.py --start_day 2025-11-29 --end_day 2026-12-08
    python scripts/fetch_weather_forecast.py --start_day 2026-06-01 --end_day 2026-06-07 --runs 0 12
    python scripts/fetch_weather_forecast.py --start_day 2026-06-01 --end_day 2026-06-01 --forecast_hours 48

One file per model run: the complete forecast of that run, as it was issued, for the
first --forecast_hours hours (default 24). Runs start at 00/06/12/18 UTC and are
archived from 2024-03-14. Which run was available at a prediction time t is decided
in processing, not here:
    zero latency (main):   newest run with start <= t
    realistic (check):     newest run with start + 6 h 12 min <= t
(6 h 12 min = ECMWF's real-time dissemination of hourly steps 0-90 ends 05:45-06:12
after the run start, per ECMWF's dissemination schedule; see assets/weather_forecast.md.)

One request per run asks for every point of a regular grid over --bbox (default: the
Taipei YouBike area, 5 x 4 = 20 points, 0.05 deg x 0.0625 deg). ECMWF IFS cells are
about 9 km, so several points share a cell: precipitation, wind, cloud cover and
visibility are then identical, while temperature and humidity are adjusted by
Open-Meteo to the elevation of each requested point. The CSV keeps both the
requested and the returned coordinates.

Each response is stored as received (gzipped JSON) and converted to CSV without
changing any value: numbers keep their exact source text, JSON null becomes an empty
cell. No cleaning is done here.

Output (<run> = run start in UTC, e.g. 2025-12-01T00Z):
    data/weather_forecast/<model>/<YYYY-MM>/<run>.csv.gz       one row per point per forecast hour
    data/weather_forecast/raw/<model>/<YYYY-MM>/<run>.json.gz  the API response (a list, one object per point)
CSV columns: run_utc, requested_latitude, requested_longitude, latitude, longitude,
elevation (of the requested point), time (Asia/Taipei, end of the hour), <variables>.

Notes for processing: precipitation, showers and gusts are over the hour ending at
`time` and are empty in the run's first hour (nothing before the run start). Wind is
km/h (CODiS: m/s), visibility m. Free API limits: 10,000 calls/day, 5,000/hour,
600/minute; a request costs about one call per point (more above 10 variables).
--max_requests stops a session before the daily limit; run again the next day to
continue (existing files are skipped).
Data (c) Open-Meteo.com, CC BY 4.0 (attribution required).
"""

import argparse
import csv
import gzip
import io
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent  # project root

API_URL = "https://single-runs-api.open-meteo.com/v1/forecast"
TIMEZONE = "Asia/Taipei"  # output times; the `run` parameter is always UTC
DEFAULT_MODEL = "ecmwf_ifs"  # ECMWF IFS HRES 9 km; single runs archived from 2024-03-14
ARCHIVE_START = date(2024, 3, 14)
RUN_HOURS = (0, 6, 12, 18)
PUBLISH_DELAY = timedelta(hours=6, minutes=12)  # skip runs that were not published yet
DEFAULT_VARIABLES = [
    "temperature_2m",
    "apparent_temperature",
    "relative_humidity_2m",
    "precipitation",
    "showers",
    "weather_code",
    "cloud_cover",
    "wind_speed_10m",
    "wind_gusts_10m",
    "visibility",
]
# Taipei YouBike stations lie within about 24.96-25.15 N, 121.45-121.63 E
DEFAULT_BBOX = (24.95, 121.4375, 25.15, 121.625)  # south, west, north, east
DEFAULT_STEP = (0.05, 0.0625)  # lat, lon
DAILY_LIMIT_HINT = "Daily API request limit exceeded"


def grid_points(bbox: tuple[float, ...], step: tuple[float, float]) -> list[tuple[float, float]]:
    s, w, n, e = bbox
    nlat = round((n - s) / step[0]) + 1
    nlon = round((e - w) / step[1]) + 1
    return [(round(s + i * step[0], 4), round(w + j * step[1], 4)) for i in range(nlat) for j in range(nlon)]


def save_gz(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    try:
        with gzip.open(tmp, "wb", compresslevel=6) as f:
            f.write(raw)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class DailyLimit(Exception):
    pass


def fetch(points, run: datetime, args, retries: int = 5) -> bytes | None:
    """The run's forecast, or None if the archive does not have this run."""
    params = {
        "latitude": ",".join(str(p[0]) for p in points),
        "longitude": ",".join(str(p[1]) for p in points),
        "run": run.strftime("%Y-%m-%dT%H:%M"),
        "hourly": ",".join(args.variables),
        "models": args.model,
        "forecast_hours": args.forecast_hours,
        "timezone": TIMEZONE,
    }
    for attempt in range(retries):
        try:
            r = requests.get(API_URL, params=params, timeout=(30, 300))
        except requests.RequestException as e:
            wait = 5 * 2**attempt
            print(f"  network error ({e}); retry in {wait}s", file=sys.stderr)
            time.sleep(wait)
            continue
        if r.status_code == 200:
            return r.content
        if r.status_code == 400:
            if "not available" in r.text:
                return None
            raise RuntimeError(f"HTTP 400: {r.text[:300]}")
        if r.status_code == 429:
            if DAILY_LIMIT_HINT in r.text:
                raise DailyLimit(r.text[:200])
            print("  HTTP 429 (minutely/hourly limit); waiting 60s", file=sys.stderr)
            time.sleep(60)
            continue
        wait = 5 * 2**attempt
        print(f"  HTTP {r.status_code}; retry in {wait}s", file=sys.stderr)
        time.sleep(wait)
    raise RuntimeError(f"giving up on run {run:%Y-%m-%dT%H}Z")


def cell(v) -> str:
    return "" if v is None else str(v)


def to_csv(raw: bytes, run: datetime, points) -> tuple[bytes, int]:
    """Rows of (point, hour); numbers keep their exact source text."""
    data = json.loads(raw, parse_float=str, parse_int=str)
    if isinstance(data, dict):  # a single point comes back as one object, not a list
        data = [data]
    variables = [k for k in data[0]["hourly"] if k != "time"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["run_utc", "requested_latitude", "requested_longitude", "latitude", "longitude", "elevation",
                "time", *variables])
    n = 0
    run_utc = run.strftime("%Y-%m-%dT%H:%M")
    for (rlat, rlon), p in zip(points, data, strict=True):
        h = p["hourly"]
        for i, t in enumerate(h["time"]):
            w.writerow([run_utc, rlat, rlon, p["latitude"], p["longitude"], cell(p.get("elevation")), t,
                        *(cell(h[v][i]) for v in variables)])
            n += 1
    return buf.getvalue().encode("utf-8"), n


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start_day", required=True, type=date.fromisoformat, help="first run day, YYYY-MM-DD (UTC)")
    p.add_argument("--end_day", required=True, type=date.fromisoformat, help="last run day, YYYY-MM-DD (UTC, inclusive)")
    p.add_argument("--runs", nargs="+", type=int, default=list(RUN_HOURS), choices=RUN_HOURS, help="run hours UTC (default all)")
    p.add_argument("--forecast_hours", type=int, default=24, help="hours of each run to keep (default 24)")
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"Open-Meteo model name (default {DEFAULT_MODEL})")
    p.add_argument("--variables", nargs="+", default=DEFAULT_VARIABLES, help="hourly variables")
    p.add_argument("--bbox", nargs=4, type=float, default=DEFAULT_BBOX, metavar=("S", "W", "N", "E"), help="grid area (default Taipei YouBike area)")
    p.add_argument("--step", nargs=2, type=float, default=DEFAULT_STEP, metavar=("LAT", "LON"), help="grid step in degrees")
    p.add_argument("--out_dir", type=Path, default=ROOT / "data" / "weather_forecast")
    p.add_argument("--sleep", type=float, default=15.0, help="seconds between requests (default 15: < 5,000 calls/hour)")
    p.add_argument("--max_requests", type=int, default=450, help="stop after this many requests (default 450: < 10,000 calls/day)")
    p.add_argument("--overwrite", action="store_true", help="re-download files that already exist")
    args = p.parse_args()

    if args.end_day < args.start_day:
        p.error("need start_day <= end_day")
    if args.model == DEFAULT_MODEL and args.start_day < ARCHIVE_START:
        print(f"note: {args.model} single runs are archived from {ARCHIVE_START}; earlier runs will be missing")
    points = grid_points(tuple(args.bbox), tuple(args.step))
    now = datetime.now(timezone.utc)
    print(f"{len(points)} points, model {args.model}, {len(args.variables)} variables, {args.forecast_hours} h per run")

    n_req = saved = skipped = missing = 0
    day = args.start_day
    try:
        while day <= args.end_day:
            for hour in sorted(args.runs):
                run = datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)
                name = f"{run:%Y-%m-%dT%H}Z"
                csv_path = args.out_dir / args.model / f"{run:%Y-%m}" / f"{name}.csv.gz"
                raw_path = args.out_dir / "raw" / args.model / f"{run:%Y-%m}" / f"{name}.json.gz"
                if run + PUBLISH_DELAY > now:
                    print(f"{name}: not published yet, skipped")
                    continue
                if csv_path.exists() and not args.overwrite:
                    skipped += 1
                    continue
                if n_req >= args.max_requests:
                    print(f"stopped after {n_req} requests (--max_requests); run again later to continue")
                    return
                if n_req:
                    time.sleep(args.sleep)
                raw = fetch(points, run, args)
                n_req += 1
                if raw is None:
                    print(f"{name}: not in the archive")
                    missing += 1
                    continue
                save_gz(raw_path, raw)
                body, n = to_csv(raw, run, points)
                save_gz(csv_path, body)
                saved += 1
                print(f"{name}: {n} rows -> {csv_path}")
            day += timedelta(days=1)
    except DailyLimit as e:
        print(f"daily API limit reached ({e}); run again tomorrow to continue", file=sys.stderr)
    finally:
        print(f"saved {saved}, skipped {skipped} (exist), missing {missing}, requests {n_req}")


if __name__ == "__main__":
    main()
