"""Fetch school locations, campus outlines and the official Taipei school list into data/school/.

Examples:
    python scripts/fetch_school.py                       # both sources
    python scripts/fetch_school.py --sources taipei
    python scripts/fetch_school.py --sources osm --bbox 24.94 121.43 25.23 121.69

Two keyless sources:

  osm     OpenStreetMap via the Overpass API: every element tagged amenity=school, university or college inside
          --bbox, which by default covers the Taipei YouBike area plus about 2 km. Kindergartens
          (amenity=kindergarten) are not fetched. The query asks for full geometry (`out geom`), so ways and
          relations come with their outline coordinates; a node is a single point.
          OSM data is (c) OpenStreetMap contributors, ODbL.

  taipei  data.taipei 臺北市各級學校代碼 (data.gov.tw/dataset/134637), Taipei Department of Education: every school in
          Taipei with its level (學層別), ownership, district, name and code, for the current school year. It has no
          coordinates, but it is the official record of which levels a school teaches (e.g. a 高中 with a 國中部).
          Processing matches it to the OSM schools by name.

Output (the CSVs hold the latest run; raw files are kept per fetch date):
    data/school/osm.csv                       one row per OSM element: osm_type, osm_id, lat, lon (nodes only),
                                              then every OSM tag as its own column with its exact text
    data/school/raw/osm_<date>.json.gz        Overpass response with geometry, as received
    data/school/taipei_codes.csv              the data.taipei CSV, UTF-8 without BOM; columns and values unchanged
    data/school/raw/taipei_codes_<date>.csv.gz  the downloaded file, as received

No cleaning is done here: building campus polygons from the geometry, matching names, deciding school levels
and computing distances belong to processing (scripts/process_data.py).
"""

import argparse
import csv
import io
import json
import sys
from datetime import date
from pathlib import Path

from fetch_mrt import OVERPASS_URLS, get, save_bytes

ROOT = Path(__file__).resolve().parent.parent  # project root
DEFAULT_BBOX = (24.94, 121.43, 25.23, 121.69)  # south, west, north, east: Taipei YouBike stations + ~2 km
AMENITIES = ("school", "university", "college")
TAIPEI_CODES_URL = (
    "https://data.taipei/api/dataset/99b04b33-2388-433d-bb40-3e7b81db5a2f"
    "/resource/d7fe0337-2a54-4a64-95a8-0cd35e66ddd8/download"
)
SOURCES = ("osm", "taipei")


def fetch_taipei(out_dir: Path, today: str) -> None:
    print("taipei: downloading the school code list from data.taipei")
    raw = get(TAIPEI_CODES_URL).content
    save_bytes(out_dir / "raw" / f"taipei_codes_{today}.csv.gz", raw, gz=True)
    text = raw.decode("utf-8-sig")  # only the BOM is dropped
    save_bytes(out_dir / "taipei_codes.csv", text.encode("utf-8"), gz=False)
    rows = list(csv.reader(io.StringIO(text)))
    print(f"  {len(rows) - 1} schools, columns {rows[0]} -> {out_dir / 'taipei_codes.csv'}")


def overpass_query(bbox: tuple[float, ...]) -> str:
    b = ",".join(str(x) for x in bbox)
    return f"""[out:json][timeout:300];
nwr["amenity"~"^({'|'.join(AMENITIES)})$"]({b});
out geom;"""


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
    rows = [{"osm_type": e["type"], "osm_id": e["id"], "lat": e.get("lat"), "lon": e.get("lon"), **e.get("tags", {})}
            for e in elements]
    columns = list(dict.fromkeys(k for r in rows for k in r))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows:
        w.writerow(["" if r.get(k) is None else str(r[k]) for k in columns])
    save_bytes(out_dir / "osm.csv", buf.getvalue().encode("utf-8"), gz=False)
    by_amenity = {a: sum(r.get("amenity") == a for r in rows) for a in AMENITIES}
    by_type = {t: sum(r["osm_type"] == t for r in rows) for t in ("node", "way", "relation")}
    print(f"  {len(rows)} elements {by_amenity}, {by_type}, {len(columns)} columns -> {out_dir / 'osm.csv'}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sources", nargs="+", choices=SOURCES, default=list(SOURCES), help="default: both")
    p.add_argument("--bbox", nargs=4, type=float, default=DEFAULT_BBOX, metavar=("S", "W", "N", "E"), help="OSM area")
    p.add_argument("--out_dir", type=Path, default=ROOT / "data" / "school")
    args = p.parse_args()
    today = date.today().isoformat()
    if "taipei" in args.sources:
        fetch_taipei(args.out_dir, today)
    if "osm" in args.sources:
        fetch_osm(args.out_dir, today, tuple(args.bbox))


if __name__ == "__main__":
    main()
