"""Fetch school locations and campus outlines from OpenStreetMap into data/school/.

Examples:
    python scripts/fetch_school.py
    python scripts/fetch_school.py --bbox 24.94 121.43 25.23 121.69

Source: OpenStreetMap via the Overpass API (keyless). Every element tagged amenity=school, university or
college inside --bbox, which by default covers the Taipei YouBike area plus about 2 km. Kindergartens
(amenity=kindergarten) are not fetched. The query asks for full geometry (`out geom`), so ways and
relations come with their outline coordinates; a node is a single point.

Why OSM: the official Taipei school list (data.taipei 臺北市各級學校代碼, data.gov.tw/dataset/134637) has names,
levels and codes but no coordinates or addresses, and the MOE university lists only have addresses.
OSM data is (c) OpenStreetMap contributors, ODbL.

Output (the CSV holds the latest run; raw files are kept per fetch date):
    data/school/osm.csv                       one row per OSM element: osm_type, osm_id, lat, lon (nodes only),
                                              then every OSM tag as its own column with its exact text
    data/school/raw/osm_<date>.json.gz        Overpass response with geometry, as received

No cleaning is done here: building campus polygons from the geometry, deciding school levels from names and
tags, and computing distances belong to processing (scripts/process_data.py).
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
    p.add_argument("--bbox", nargs=4, type=float, default=DEFAULT_BBOX, metavar=("S", "W", "N", "E"))
    p.add_argument("--out_dir", type=Path, default=ROOT / "data" / "school")
    args = p.parse_args()
    fetch_osm(args.out_dir, date.today().isoformat(), tuple(args.bbox))


if __name__ == "__main__":
    main()
