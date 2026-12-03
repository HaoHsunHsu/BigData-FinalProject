"""Fetch TDX historical bike data (Availability and Station/Date) into data/ubike/.

Examples:
    python scripts/fetch_ubike.py --start_day 2026-06-01 --end_day 2026-06-30
    python scripts/fetch_ubike.py --start_day 2026-06-01 --end_day 2026-06-30 --api availability --days_per_file 7
    python scripts/fetch_ubike.py --start_day 2026-06-01 --end_day 2026-06-03 --api station --city NewTaipei

Output: data/ubike/<api>/<City>/<start>.csv.gz (1 day per file)
        data/ubike/<api>/<City>/<start>_<end>.csv.gz (several days per file)

Station files that span several days get an extra leading `Date` column,
because each day repeats every station.
"""

import argparse
import gzip
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent  # project root

AUTH_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
BASE_URL = "https://tdx.transportdata.tw/api/historical/v2/Historical/Bike"
APIS = ("availability", "station")
MAX_DAYS_PER_AVAILABILITY_REQUEST = 7  # API limit
BOM = "﻿".encode()


class TDXClient:
    def __init__(self, client_id: str, client_secret: str, sleep: float = 0.0):
        self.sleep = sleep
        self._last_request = 0.0
        self.client_id = client_id
        self.client_secret = client_secret
        self.session = requests.Session()
        self.token = None

    def _refresh_token(self) -> None:
        r = self.session.post(
            AUTH_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            timeout=30,
        )
        r.raise_for_status()
        self.token = r.json()["access_token"]

    def get(self, url: str, params: dict, retries: int = 5) -> requests.Response:
        """GET with streaming, token refresh on 401 and backoff on 429/5xx."""
        if self.token is None:
            self._refresh_token()
        attempt = -1
        while attempt < retries - 1:
            attempt += 1
            # polite pause between consecutive requests
            wait = self.sleep - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()
            try:
                r = self.session.get(
                    url,
                    params=params,
                    headers={"authorization": f"Bearer {self.token}", "Accept-Encoding": "gzip"},
                    stream=True,
                    timeout=(30, 600),
                )
            except requests.RequestException as e:
                wait = 2**attempt
                print(f"  network error ({e}); retry in {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            if r.status_code == 200:
                return r
            if r.status_code == 204:
                # TDX has no data for this query (e.g. a missing day)
                print(f"  WARNING: HTTP 204 no data for {r.url}", file=sys.stderr)
                return r
            r.close()
            if r.status_code == 401:
                self._refresh_token()
                continue
            if r.status_code == 429:
                # TDX historical API: 5 requests/minute per key. Wait as told;
                # doesn't count as a failed attempt.
                wait = int(r.headers.get("Retry-After", 60)) + 1
                print(f"  HTTP 429 (rate limit); waiting {wait}s", file=sys.stderr)
                time.sleep(wait)
                attempt -= 1
                continue
            if r.status_code >= 500:
                wait = 2**attempt
                print(f"  HTTP {r.status_code}; retry in {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            raise RuntimeError(f"HTTP {r.status_code} for {r.url}: {r.text[:300]}")
        raise RuntimeError(f"giving up on {url} {params}")


def daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def chunks(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i : i + n]


def stream_csv(
    resp: requests.Response, out, write_header: bool, prefix_col: str | None = None
) -> tuple[int, bool]:
    """Copy a CSV response into `out`.

    Returns (data rows written, whether the response had a header line);
    an empty response (HTTP 204) gives (0, False).

    Drops the BOM+header line unless `write_header`. If `prefix_col` is given,
    prepends a `Date` column (header) / the value (rows) to every line.
    """
    rows = 0
    first = True
    pending = b""
    for chunk in resp.iter_content(chunk_size=1 << 20):
        pending += chunk
        lines = pending.split(b"\n")
        pending = lines.pop()
        for line in lines:
            if first:
                first = False
                if write_header:
                    header = line.removeprefix(BOM)
                    if prefix_col is not None:
                        header = b"Date," + header
                    out.write(BOM + header + b"\n")
                continue
            if not line.strip():
                continue
            if prefix_col is not None:
                line = prefix_col.encode() + b"," + line
            out.write(line + b"\n")
            rows += 1
    if pending.strip() and not first:
        if prefix_col is not None:
            pending = prefix_col.encode() + b"," + pending
        out.write(pending + b"\n")
        rows += 1
    return rows, not first


def fetch_availability(client: TDXClient, city: str, days: list[date], out) -> int:
    rows, need_header = 0, True
    for batch in chunks(days, MAX_DAYS_PER_AVAILABILITY_REQUEST):
        dates = batch[0].isoformat() if len(batch) == 1 else f"{batch[0]}~{batch[-1]}"
        print(f"  availability {city} {dates}")
        with client.get(
            f"{BASE_URL}/Availability/{city}", {"Dates": dates, "$format": "CSV"}
        ) as r:
            n, had_header = stream_csv(r, out, write_header=need_header)
        rows += n
        need_header = need_header and not had_header
    return rows


def fetch_station(client: TDXClient, city: str, days: list[date], out) -> int:
    rows, need_header = 0, True
    multi = len(days) > 1
    for d in days:
        print(f"  station {city} {d}")
        with client.get(f"{BASE_URL}/Station/Date/{d}/City/{city}", {"$format": "CSV"}) as r:
            n, had_header = stream_csv(r, out, write_header=need_header, prefix_col=d.isoformat() if multi else None)
        if not had_header:
            print(f"  WARNING: no station data for {d}", file=sys.stderr)
        rows += n
        need_header = need_header and not had_header
    return rows


FETCHERS = {"availability": fetch_availability, "station": fetch_station}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start_day", required=True, type=date.fromisoformat, help="YYYY-MM-DD (inclusive; may be after --start_day to fetch newest-first)")
    p.add_argument("--end_day", required=True, type=date.fromisoformat, help="YYYY-MM-DD (inclusive; may be after --start_day to fetch newest-first)")
    p.add_argument("--api", nargs="+", choices=[*APIS, "all"], default=["all"], help="which API(s) to fetch")
    p.add_argument("--days_per_file", type=int, default=1, help="days per output .csv.gz (default 1)")
    p.add_argument("--city", default="Taipei", help="TDX city, e.g. Taipei, NewTaipei (default Taipei)")
    p.add_argument("--out_dir", type=Path, default=ROOT / "data" / "ubike")
    p.add_argument("--sleep", type=float, default=12.5, help="min seconds between requests; TDX allows 5/min per key (default 12.5)")
    p.add_argument("--overwrite", action="store_true", help="re-download files that already exist")
    args = p.parse_args()

    if args.days_per_file < 1:
        p.error("--days_per_file must be >= 1")
    apis = APIS if "all" in args.api else tuple(dict.fromkeys(args.api))

    load_dotenv(ROOT / ".env")
    try:
        client = TDXClient(os.environ["TDX_CLIENT_ID"], os.environ["TDX_CLIENT_SECRET"], sleep=args.sleep)
    except KeyError as e:
        sys.exit(f"missing {e.args[0]} in .env")

    # start_day > end_day is allowed: days are then fetched newest-first.
    # Each file still holds its days in chronological order.
    all_days = list(daterange(min(args.start_day, args.end_day), max(args.start_day, args.end_day)))
    if args.start_day > args.end_day:
        all_days.reverse()
    for api in apis:
        out_dir = args.out_dir / api / args.city
        out_dir.mkdir(parents=True, exist_ok=True)
        for group in chunks(all_days, args.days_per_file):
            group = sorted(group)
            name = group[0].isoformat() if len(group) == 1 else f"{group[0]}_{group[-1]}"
            path = out_dir / f"{name}.csv.gz"
            if path.exists() and not args.overwrite:
                print(f"skip {path} (exists)")
                continue
            tmp = path.with_suffix(".gz.part")
            try:
                with gzip.open(tmp, "wb", compresslevel=6) as out:
                    rows = FETCHERS[api](client, args.city, group, out)
                tmp.replace(path)
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise
            note = "  (WARNING: no data rows)" if rows == 0 else ""
            print(f"wrote {path}: {rows:,} rows{note}")


if __name__ == "__main__":
    main()
