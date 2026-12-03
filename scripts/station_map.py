"""Station maps: a static PNG (shows everywhere) and GeoJSON (GitHub renders it as an interactive map).

Writes:
    assets/maps/<city>_stations.png         YouBike stations (latest downloaded day) + weather stations
    assets/maps/<city>_stations.geojson     the same as GeoJSON
    assets/maps/<city>_weather_stations.geojson
and replaces the ```geojson block between the station-map markers in assets/weather.md.

Markers follow CODiS's colours: red = staffed (46), olive = automatic weather (C0),
orange = automatic rain (C1), green = agricultural; YouBike stations are small blue markers.

Run:  python scripts/station_map.py [--city Taipei]
"""

import argparse
import csv
import gzip
import json
import math
import re
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parent.parent
CITY_COUNTY = {"Taipei": "臺北市", "NewTaipei": "新北市"}  # extend with fetch_weather.CITY_COUNTY if needed
TYPE_STYLE = {  # (label, colour)
    "46": ("staffed (46)", "#e53e3e"),
    "C0": ("automatic weather (C0)", "#9c8a1e"),
    "C1": ("automatic rain (C1)", "#dd6b20"),
    "agr": ("agricultural", "#38a169"),
}
BIKE_COLOR = "#2b6cb0"
LABEL_LEFT = {"C0AC40"}  # labels drawn left of the marker so they do not cover a neighbour
START, END = "<!-- station-map:start -->", "<!-- station-map:end -->"


def weather_type(row: dict) -> str:
    if row["stationAttribute"] == "agr":
        return "agr"
    return row["stationID"][:2]


def weather_features(city: str) -> list[dict]:
    today = date.today().isoformat()
    with open(ROOT / "data" / "weather" / "stations.csv", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["countryName"] == CITY_COUNTY[city]]
    feats = []
    for r in rows:
        if r["stationEndDate"] and r["stationEndDate"] < today:
            continue
        label, color = TYPE_STYLE[weather_type(r)]
        feats.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [float(r["longitude"]), float(r["latitude"])]},
            "properties": {
                "dataset": "weather",
                "stationID": r["stationID"],
                "name": r["stationName"],
                "type": label,
                "altitude_m": r["altitude"],
                "since": r["stationStartDate"],
                "marker-color": color,
                "marker-size": "medium",
            },
        })
    return sorted(feats, key=lambda f: f["properties"]["stationID"])


def bike_features(city: str) -> tuple[list[dict], str]:
    files = sorted((ROOT / "data" / "ubike" / "station" / city).glob("*.csv.gz"))
    if not files:
        return [], ""
    latest = files[-1]
    with gzip.open(latest, "rt", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    day = latest.name[:10]
    if rows and "Date" in rows[0]:
        day = max(r["Date"] for r in rows)
        rows = [r for r in rows if r["Date"] == day]
    feats = [{
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [float(r["PositionLon"]), float(r["PositionLat"])]},
        "properties": {
            "dataset": "ubike",
            "StationUID": r["StationUID"],
            "name": r["StationNameZh_tw"],
            "capacity": r["BikesCapacity"],
            "marker-color": BIKE_COLOR,
            "marker-size": "small",
        },
    } for r in rows]
    return sorted(feats, key=lambda f: f["properties"]["StationUID"]), day


def draw_png(bikes: list[dict], weather: list[dict], day: str, city: str, path: Path) -> None:
    cjk = [f.name for f in font_manager.fontManager.ttflist if "CJK TC" in f.name]
    plt.rcParams["font.family"] = [cjk[0], "DejaVu Sans"] if cjk else ["DejaVu Sans"]
    fig, ax = plt.subplots(figsize=(9, 10))
    if bikes:
        xs, ys = zip(*(f["geometry"]["coordinates"] for f in bikes))
        ax.scatter(xs, ys, s=4, c=BIKE_COLOR, alpha=0.45, linewidths=0, zorder=2)
        lat0 = sum(ys) / len(ys)
    else:
        lat0 = 25.05
    for f in weather:
        x, y = f["geometry"]["coordinates"]
        p = f["properties"]
        ax.scatter([x], [y], s=110, c=p["marker-color"], edgecolors="white", linewidths=1.2, zorder=4)
        label = p["name"] if cjk else p["stationID"]
        left = p["stationID"] in LABEL_LEFT
        ax.annotate(f"{label}\n{p['stationID']}" if cjk else label, (x, y), xytext=(-6 if left else 6, 4),
                    ha="right" if left else "left", textcoords="offset points", fontsize=8.5, color="#2d3748",
                    zorder=3,
                    bbox=dict(fc="white", ec="none", alpha=0.7, pad=0.6))
    ax.set_aspect(1 / math.cos(math.radians(lat0)))  # equal distances in x and y
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    ax.grid(color="#e2e8f0", lw=0.6, zorder=0)
    handles = [Line2D([], [], ls="", marker="o", ms=5, color=BIKE_COLOR, alpha=0.6,
                      label=f"YouBike station ({len(bikes)}, {day})")]
    used = {f["properties"]["type"] for f in weather}
    for label, color in TYPE_STYLE.values():
        if label in used:
            n = sum(f["properties"]["type"] == label for f in weather)
            handles.append(Line2D([], [], ls="", marker="o", ms=9, color=color, mec="white",
                                  label=f"weather: {label} ({n})"))
    ax.legend(handles=handles, loc="lower left", fontsize=9, framealpha=0.9)
    ax.set_title(f"{city}: YouBike and weather stations", fontsize=13, fontweight="bold", color="#2d3748")
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def dumps(feats: list[dict]) -> str:
    """FeatureCollection with one feature per line (short, readable diffs)."""
    lines = ",\n".join(json.dumps(f, ensure_ascii=False) for f in feats)
    return '{"type": "FeatureCollection", "features": [\n' + lines + "\n]}"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--city", default="Taipei", choices=CITY_COUNTY)
    args = p.parse_args()

    out = ROOT / "assets" / "maps"
    out.mkdir(parents=True, exist_ok=True)
    weather = weather_features(args.city)
    bikes, day = bike_features(args.city)
    stem = args.city.lower()

    (out / f"{stem}_weather_stations.geojson").write_text(dumps(weather) + "\n", encoding="utf-8")
    (out / f"{stem}_stations.geojson").write_text(dumps(bikes + weather) + "\n", encoding="utf-8")
    draw_png(bikes, weather, day, args.city, out / f"{stem}_stations.png")
    print(f"{len(weather)} weather stations, {len(bikes)} YouBike stations ({day}) -> {out}")

    md = ROOT / "assets" / "weather.md"
    text = md.read_text(encoding="utf-8")
    if START in text and END in text:
        block = f"{START}\n```geojson\n{dumps(weather)}\n```\n{END}"
        text = re.sub(re.escape(START) + ".*?" + re.escape(END), lambda _: block, text, flags=re.S)
        md.write_text(text, encoding="utf-8")
        print(f"updated map in {md}")


if __name__ == "__main__":
    main()
