"""Fetch CWA CODiS hourly weather observations into data/weather/.

Examples:
    python scripts/fetch_weather.py --start_day 2026-06-01 --end_day 2026-06-07
    python scripts/fetch_weather.py --start_day 2026-06-01 --end_day 2026-06-07 --city NewTaipei
    python scripts/fetch_weather.py --start_day 2026-06-01 --end_day 2026-06-07 --stations 466920 C0AH70
    python scripts/fetch_weather.py --start_day 2026-06-01 --end_day 2026-06-30 --days_per_file 1

Fetches every station in the city that was in service during each file's days
(staffed 46xxxx, automatic C0 weather / C1 rain-only, agricultural), one
request per station per file (--days_per_file days, default 7, counted from
--start_day). Each response is stored as received (gzipped JSON) and
converted to CSV without changing any value: numbers keep their exact source
text, codes such as -99.5 and the 23:59 label stay, JSON null becomes an
empty cell. No cleaning is done here.

Output:
    data/weather/<City>/<StationID>/<start>_<end>.csv.gz       one row per DataTime; columns StationID,
                                                               DataTime, <Element>_<SubKey> (flags end in "f")
    data/weather/raw/<City>/<StationID>/<start>_<end>.json.gz  POST /api/station response for those days
    (a file of a single day is named <day>.csv.gz / <day>.json.gz)
    data/weather/stations.csv                             station list, all fields (latest run)
    data/weather/raw/station_list.json.gz                 GET /api/station_list response

Notes for processing: DataTime is the END of the hour and the last hour of a
day is labelled 23:59; see assets/codis-readme.pdf for fields and codes. CODiS adds a
day by noon the next day, so files that would include a day not complete yet
are not fetched (a later run fetches them).
"""

import argparse
import csv
import gzip
import io
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent  # project root

STATION_URL = "https://codis.cwa.gov.tw/api/station"
STATION_LIST_URL = "https://codis.cwa.gov.tw/api/station_list"
MAX_DAYS_PER_REQUEST = 31

# TDX city names (as in fetch_ubike.py) -> CODiS countryName
CITY_COUNTY = {
    "Taipei": "臺北市",
    "NewTaipei": "新北市",
    "Keelung": "基隆市",
    "Taoyuan": "桃園市",
    "Hsinchu": "新竹市",
    "HsinchuCounty": "新竹縣",
    "MiaoliCounty": "苗栗縣",
    "Taichung": "臺中市",
    "ChanghuaCounty": "彰化縣",
    "NantouCounty": "南投縣",
    "YunlinCounty": "雲林縣",
    "Chiayi": "嘉義市",
    "ChiayiCounty": "嘉義縣",
    "Tainan": "臺南市",
    "Kaohsiung": "高雄市",
    "PingtungCounty": "屏東縣",
    "YilanCounty": "宜蘭縣",
    "HualienCounty": "花蓮縣",
    "TaitungCounty": "臺東縣",
    "PenghuCounty": "澎湖縣",
    "KinmenCounty": "金門縣",
    "LienchiangCounty": "連江縣",
}


class CodisError(RuntimeError):
    """CODiS answered, but with an error (e.g. an unsupported station type)."""


class CodisClient:
    def __init__(self, sleep: float = 1.0):
        self.sleep = sleep
        self._last_request = 0.0
        self.session = requests.Session()

    def request(self, method: str, url: str, data: dict | None = None, retries: int = 5) -> tuple[bytes, dict]:
        """Return (raw body, parsed body); polite pause, backoff on network/5xx errors."""
        for attempt in range(retries):
            wait = self.sleep - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()
            try:
                r = self.session.request(method, url, data=data, timeout=(30, 300))
                if r.status_code >= 500:
                    raise requests.HTTPError(f"HTTP {r.status_code}")
                raw = r.content
                body = json.loads(raw)
            except (requests.RequestException, ValueError) as e:
                wait = 2**attempt
                print(f"  request failed ({e}); retry in {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            if body.get("code") != 200:
                raise CodisError(f"code {body.get('code')}: {body.get('message')}")
            return raw, body
        raise RuntimeError(f"giving up on {url} {data}")

    def station_list(self) -> tuple[bytes, dict]:
        return self.request("GET", STATION_LIST_URL)

    def hourly(self, station_id: str, stn_type: str, start: date, end: date) -> tuple[bytes, dict]:
        return self.request(
            "POST",
            STATION_URL,
            {
                "date": f"{start}T00:00:00.000+08:00",
                "type": "report_date",
                "stn_ID": station_id,
                "stn_type": stn_type,
                "start": f"{start}T00:00:00",
                "end": f"{end}T23:59:59",
            },
        )


def stn_type(station: dict) -> str:
    """CODiS stn_type: cwb, agr, or auto_<ID prefix> (auto_C0, auto_C1)."""
    attr = station["stationAttribute"]
    return f"auto_{station['stationID'][:2]}" if attr == "auto" else attr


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


def flatten(obj: dict, prefix: str = "") -> dict:
    """{"A": {"b": 1}} -> {"A_b": 1}; values are left untouched."""
    out = {}
    for k, v in obj.items():
        key = f"{prefix}_{k}" if prefix else k
        if isinstance(v, dict):
            out.update(flatten(v, key))
        else:
            out[key] = v
    return out


def cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def to_csv(records: list[dict]) -> bytes:
    """Rows of flattened records; columns in first-seen order."""
    rows = [flatten(r) for r in records]
    columns = list(dict.fromkeys(k for r in rows for k in r))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows:
        w.writerow([cell(r.get(c)) for c in columns])
    return buf.getvalue().encode("utf-8")


def parse_exact(raw: bytes) -> dict:
    """Parse JSON keeping numbers as their source text (no float rounding)."""
    return json.loads(raw, parse_float=str, parse_int=str)


def in_service(s: dict, first: date, last: date) -> bool:
    """Whether the station was in service on any day of first..last."""
    start = s.get("stationStartDate") or "0001-01-01"
    end = s.get("stationEndDate") or "9999-12-31"
    return start <= last.isoformat() and end >= first.isoformat()


def last_complete_day() -> date:
    """CODiS adds a day's data by noon the next day."""
    now = datetime.now()
    return now.date() - timedelta(days=1 if now.hour >= 12 else 2)


def daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def chunks(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i : i + n]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start_day", required=True, type=date.fromisoformat, help="YYYY-MM-DD (inclusive)")
    p.add_argument("--end_day", required=True, type=date.fromisoformat, help="YYYY-MM-DD (inclusive)")
    p.add_argument("--city", default="Taipei", choices=CITY_COUNTY, help="TDX city name (default Taipei)")
    p.add_argument("--days_per_file", type=int, default=7, help=f"days per output file, 1-{MAX_DAYS_PER_REQUEST} (default 7)")
    p.add_argument("--stations", nargs="+", help="only these station IDs (default: every station in the city)")
    p.add_argument("--out_dir", type=Path, default=ROOT / "data" / "weather")
    p.add_argument("--sleep", type=float, default=1.0, help="min seconds between requests (default 1)")
    p.add_argument("--overwrite", action="store_true", help="re-download files that already exist")
    args = p.parse_args()
    if not 1 <= args.days_per_file <= MAX_DAYS_PER_REQUEST:
        p.error(f"--days_per_file must be 1-{MAX_DAYS_PER_REQUEST}")

    client = CodisClient(sleep=args.sleep)
    raw, body = client.station_list()
    save_gz(args.out_dir / "raw" / "station_list.json.gz", raw)
    all_stations = [
        {"stationAttribute": group["stationAttribute"], **s} for group in body["data"] for s in group["item"]
    ]
    exact = parse_exact(raw)
    stations_csv = to_csv(
        [{"stationAttribute": group["stationAttribute"], **s} for group in exact["data"] for s in group["item"]]
    )
    tmp = args.out_dir / "stations.csv.part"
    tmp.write_bytes(stations_csv)
    tmp.replace(args.out_dir / "stations.csv")
    if args.stations:
        by_id = {s["stationID"]: s for s in all_stations}
        unknown = [sid for sid in args.stations if sid not in by_id]
        if unknown:
            sys.exit(f"unknown station IDs: {' '.join(unknown)}")
        stations = [by_id[sid] for sid in dict.fromkeys(args.stations)]
    else:
        county = CITY_COUNTY[args.city]
        stations = [s for s in all_stations if s["countryName"] == county]
    stations.sort(key=lambda s: s["stationID"])

    first, last = sorted((args.start_day, args.end_day))
    complete = last_complete_day()
    for group in chunks(list(daterange(first, last)), args.days_per_file):
        start, end = group[0], group[-1]
        name = f"{start}" if start == end else f"{start}_{end}"
        if end > complete:
            print(f"{args.city} {name}: not complete in CODiS yet (last complete day {complete}); not fetched", file=sys.stderr)
            continue
        active = [s for s in stations if in_service(s, start, end)]
        print(f"{args.city} {name}: {len(active)} stations")
        saved = skipped = empty = 0
        for s in active:
            sid = s["stationID"]
            path = args.out_dir / args.city / sid / f"{name}.csv.gz"
            if path.exists() and not args.overwrite:
                skipped += 1
                continue
            try:
                raw, body = client.hourly(sid, stn_type(s), start, end)
            except CodisError as e:
                print(f"  WARNING: {sid} ({stn_type(s)}) {name}: {e}", file=sys.stderr)
                continue
            if not body.get("data"):
                empty += 1
                print(f"  WARNING: {sid} {name}: no data, not saved", file=sys.stderr)
                continue
            records = [
                {"StationID": block["StationID"], **rec}
                for block in parse_exact(raw)["data"]
                for rec in block["dts"]
            ]
            save_gz(args.out_dir / "raw" / args.city / sid / f"{name}.json.gz", raw)
            save_gz(path, to_csv(records))
            saved += 1
        print(f"  saved {saved}, skipped {skipped} (exist), empty {empty}")


if __name__ == "__main__":
    main()
