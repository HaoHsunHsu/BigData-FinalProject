"""Fetch MRT station and exit locations into data/mrt/.

Examples:
    python scripts/fetch_mrt.py
    python scripts/fetch_mrt.py --sources trtc
    python scripts/fetch_mrt.py --sources osm --bbox 24.80 121.15 25.30 121.70

Two keyless sources (TDX Rail/Metro would need an API key):

  trtc  Taipei Metro and Circular line station exits, data.taipei 臺北捷運車站出入口座標
        (data.gov.tw/dataset/128428). The file is Big5; it is stored as
        received and converted to UTF-8 CSV without changing any value.
        Does not cover the Sanying line, light rail or Taoyuan Airport MRT.

  osm   OpenStreetMap via the Overpass API: every metro / light-rail station
        (railway=station|halt|tram_stop) and every subway entrance inside
        --bbox, which by default covers Taipei, New Taipei and the Taoyuan
        Airport MRT. One CSV row per OSM element: osm_type, osm_id, lat, lon
        (the centre for ways/relations), then every OSM tag as its own column
        with its exact text. No filtering by operator here.
        OSM data is (c) OpenStreetMap contributors, ODbL.

Output (CSVs hold the latest run; raw files are kept per fetch date):
    data/mrt/trtc_exits.csv                   UTF-8, same columns and values as the source
    data/mrt/raw/trtc_exits_<date>.csv.gz     the downloaded Big5 file, as received
    data/mrt/osm.csv                          stations + entrances, all tags
    data/mrt/raw/osm_<date>.json.gz           Overpass response, as received

No cleaning is done here: matching exits to stations, filtering by operator
and computing distances belong to processing.
"""

import argparse
import csv
import gzip
import io
import json
import sys
import time
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent  # project root

TRTC_EXITS_URL = (
    "https://data.taipei/api/dataset/cfa4778c-62c1-497b-b704-756231de348b"
    "/resource/307a7f61-e302-4108-a817-877ccbfca7c1/download"
)
TRTC_ENCODING = "cp950"  # Big5 as used on Windows; superset of plain Big5
OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
DEFAULT_BBOX = (24.80, 121.15, 25.30, 121.70)  # south, west, north, east
USER_AGENT = "bda-final-mrt-fetcher"
SOURCES = ("trtc", "osm")


def save_bytes(path: Path, raw: bytes, gz: bool) -> None:
    """Write via a .part file so an interrupted run leaves no broken file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    try:
        if gz:
            with gzip.open(tmp, "wb", compresslevel=6) as f:
                f.write(raw)
        else:
            tmp.write_bytes(raw)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def get(url: str, retries: int = 4, method: str = "GET", **kw) -> requests.Response:
    for attempt in range(retries):
        try:
            r = requests.request(method, url,headers={"User-Agent": USER_AGENT}, timeout=(30, 300), **kw)
        except requests.RequestException as e:
            r, err = None, str(e)
        else:
            if r.status_code == 200:
                return r
            err = f"HTTP {r.status_code}"
        wait = 5 * 2**attempt
        print(f"  {err} from {url}; retry in {wait}s", file=sys.stderr)
        time.sleep(wait)
    raise RuntimeError(f"giving up on {url}")


def fetch_trtc(out_dir: Path, today: str) -> None:
    print("trtc: downloading station exits from data.taipei")
    raw = get(TRTC_EXITS_URL).content
    save_bytes(out_dir / "raw" / f"trtc_exits_{today}.csv.gz", raw, gz=True)
    text = raw.decode(TRTC_ENCODING)  # only the encoding changes
    save_bytes(out_dir / "trtc_exits.csv", text.encode("utf-8"), gz=False)
    rows = list(csv.reader(io.StringIO(text)))
    print(f"  {len(rows) - 1} exits -> {out_dir / 'trtc_exits.csv'}")


def overpass_query(bbox: tuple[float, ...]) -> str:
    b = ",".join(str(x) for x in bbox)
    return f"""[out:json][timeout:180];
(
  nwr["railway"~"^(station|halt)$"]["station"~"subway|light_rail|monorail"]({b});
  nwr["railway"="tram_stop"]({b});
  node["railway"="subway_entrance"]({b});
);
out center tags;"""


def fetch_osm(out_dir: Path, today: str, bbox: tuple[float, ...]) -> None:
    query = overpass_query(bbox)
    raw = None
    for url in OVERPASS_URLS:
        print(f"osm: querying {url}")
        try:
            r = get(url, retries=2, method="POST", data={"data": query})
        except RuntimeError as e:
            print(f"  {e}", file=sys.stderr)
            continue
        if r.content.lstrip().startswith(b"{"):  # busy servers answer 200 with an HTML/text note
            raw = r.content
            break
        print(f"  not JSON: {r.text[:120]!r}", file=sys.stderr)
    if raw is None:
        raise RuntimeError("every Overpass server failed; try again later")
    save_bytes(out_dir / "raw" / f"osm_{today}.json.gz", raw, gz=True)

    elements = json.loads(raw)["elements"]
    rows = []
    for e in elements:
        c = e.get("center", e)  # ways/relations carry a centre point
        rows.append({"osm_type": e["type"], "osm_id": e["id"], "lat": c.get("lat"), "lon": c.get("lon"), **e.get("tags", {})})
    columns = list(dict.fromkeys(k for r in rows for k in r))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows:
        w.writerow(["" if r.get(k) is None else str(r[k]) for k in columns])
    save_bytes(out_dir / "osm.csv", buf.getvalue().encode("utf-8"), gz=False)
    n_entr = sum(r.get("railway") == "subway_entrance" for r in rows)
    print(f"  {len(rows) - n_entr} stations + {n_entr} entrances, {len(columns)} columns -> {out_dir / 'osm.csv'}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sources", nargs="+", choices=SOURCES, default=list(SOURCES), help="default: both")
    p.add_argument("--bbox", nargs=4, type=float, default=DEFAULT_BBOX, metavar=("S", "W", "N", "E"), help="OSM area (default Taipei + New Taipei + Taoyuan Airport MRT)")
    p.add_argument("--out_dir", type=Path, default=ROOT / "data" / "mrt")
    args = p.parse_args()

    today = date.today().isoformat()
    if "trtc" in args.sources:
        fetch_trtc(args.out_dir, today)
    if "osm" in args.sources:
        fetch_osm(args.out_dir, today, tuple(args.bbox))


if __name__ == "__main__":
    main()
