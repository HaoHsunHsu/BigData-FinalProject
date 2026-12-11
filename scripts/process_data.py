"""Build the processed datasets in data/processed/ (Parquet, zstd).

Planned outputs:
  bike_availability/          done   every availability record + day_of_week, one file per week
  bike_station.parquet        done   one row per station + nearest MRT exit, school, weather station, forecast point
  mrt_station.parquet         done   one row per MRT exit / entrance
  weather.parquet             done   CODiS 466920 + low-altitude C0 stations, decoded
  weather_forecast.parquet    done   all ECMWF IFS runs

bike_availability
  Input: data/ubike/availability/<City>/*.csv.gz (TDX, see assets/ubike.md). One output row per input row; the
  original TDX column names and values are kept, only typed:
    StationUID, StationID, ServiceStatus, ServiceType                        string
    AvailableRentBikes, AvailableReturnBikes, GeneralBikes, ElectricBikes    int16
    SrcUpdateTime, UpdateTime                                                timestamp, time zone Asia/Taipei
  Added:
    day_of_week   int8, 0 = Sunday, 1 = Monday ... 6 = Saturday, of SrcUpdateTime in Taipei time
  Split by week of SrcUpdateTime (Taipei time, Sunday to Saturday like day_of_week), one file per week named
  by the first and last date it holds (a partial week has fewer days):
    bike_availability/<YYYY-MM-DD>_<YYYY-MM-DD>.parquet
    pd.read_parquet([".../2026-10-18_2026-10-24.parquet", ".../2026-10-25_2026-10-31.parquet"])
  A week of every-minute data (from 2026-08-31) is about 18 M rows: about 2 GB as a DataFrame, 4 GB peak while
  loading. A whole such month needs about 18 GB, so load a few weeks at a time.
  Rows are sorted by StationUID, SrcUpdateTime within each input file's part of a week (one row group each).
  Exact duplicate rows are dropped. Rows whose SrcUpdateTime is outside the date range in their file's name are
  kept but counted, as a check that two files never hold the same record.

mrt_station
  Input: data/mrt/trtc_exits.csv and data/mrt/osm.csv (see assets/mrt.md). One row per exit, 169 stations:
    - Stations are the OSM stations, minus the airport Skytrain (not MRT) and the unnamed way, merged by name, so a
      transfer hub mapped once per operator or line is one station listing all its codes and lines.
    - Exits of stations covered by TRTC (Taipei Metro, Circular line) come from trtc_exits.csv (official). The
      OSM entrances at those stations would duplicate them and are not used.
    - Other stations use OSM entrances, each assigned to its nearest station, dropping entrances more than 500 m
      from any station and emergency exits (緊急出口 in the name).
    - A station with no exit at all gets its station point as its only row (exit_name empty).
  Columns: station_name, station_name_en, station_refs, lines, network (";" between several), station_lat,
  station_lon, exit_name, exit_lat, exit_lon, accessible (bool, empty if unknown), source (trtc / osm_entrance /
  osm_station). Distances to MRT use exit_lat / exit_lon. network: OSM's 桃園捷運 is written 桃園機場捷運 (same line A).

weather
  Input: data/weather/<City>/<StationID>/*.csv.gz (CODiS, see assets/weather.md) for 466920 and the C0 stations at
  most 400 m high that are in service (the stations bike_station links to). One row per station and hour as served.
  Every CODiS column is kept under its own name, except the flag columns (<column>f), with special codes decoded
  as the CODiS website does (SpecialVal() in codis.cwa.gov.tw/Common/global.js):
    Precipitation_Accumulation, PrecipitationDuration_Total   -9.8 (trace) -> 0, -9.5 (fault) -> missing
    SunshineDuration_Total   -9.7 / -9.6 / -9.5 -> missing;  GlobalSolarRadiation_Accumulation   -9.95 / -9.97 / -9.91
    TotalCloudAmount_*   -9.7;  *Direction*   999.9 (variable) -> missing;  any column: values below -90 -> missing
  Added:
    time                  end of the hour, timestamp Asia/Taipei; DataTime "23:59" becomes the next day's 00:00
    precipitation_trace   bool, Precipitation_Accumulation was -9.8 (rain under 0.5 mm)
  DataTime and PeakGust_MaximumTime are kept as text; units are as served (wind m/s).

weather_forecast
  Input: data/weather_forecast/ecmwf_ifs/<YYYY-MM>/<run>.csv.gz (Open-Meteo single runs, see
  assets/weather_forecast.md), runs 2025-11-29 00Z .. 2026-11-29 18Z. One row per run, point and forecast hour;
  every run is kept, the run to use is chosen at feature time. Original column names and values, typed:
    run_utc               timestamp UTC (run start)
    time                  timestamp Asia/Taipei (served as local time); accumulations cover the hour before it
    requested_latitude, requested_longitude   key to bike_station.forecast_lat / forecast_lon
  Added:
    run_time              run_utc in Asia/Taipei, comparable with time and the bike timestamps
    lead_h                int8, hours from run_time to time (0..23)
  At lead 0, precipitation, showers, weather_code and wind_gusts_10m are empty (the hour before the run).
  Missing runs (4 a day expected) are listed in the build output; the build does not stop.
  Run choice at prediction time t (assets/weather_forecast.md): zero latency = newest run with run_time <= t;
  realistic = newest run with run_time + 6 h 12 min <= t (ECMWF's publication time). Units as served (wind km/h).

The raw files are never changed. Run from the project root:
  python scripts/process_data.py                                  # all outputs
  python scripts/process_data.py --outputs mrt_station
  python scripts/process_data.py --limit 2 --out_dir /tmp/test     # quick test on the first 2 files
"""

import argparse
import gzip
import json
import math
import re
import shutil
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pv
import pyarrow.parquet as pq
import shapely
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid

from fetch_weather_forecast import DEFAULT_BBOX as FC_BBOX, DEFAULT_STEP as FC_STEP, grid_points

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUT_DIR = DATA_DIR / "processed"
TZ = "Asia/Taipei"
COMPRESSION = "zstd"

AVAILABILITY_TYPES = {
    "StationUID": pa.string(),
    "StationID": pa.string(),
    "ServiceStatus": pa.string(),
    "ServiceType": pa.string(),
    "AvailableRentBikes": pa.int16(),
    "AvailableReturnBikes": pa.int16(),
    "SrcUpdateTime": pa.timestamp("s", tz=TZ),
    "UpdateTime": pa.timestamp("s", tz=TZ),
    "GeneralBikes": pa.int16(),
    "ElectricBikes": pa.int16(),
}
AVAILABILITY_SCHEMA = pa.schema(list(AVAILABILITY_TYPES.items()) + [("day_of_week", pa.int8())])


def file_dates(path: Path) -> tuple[date, date]:
    """Date range from a fetcher file name: <start>_<end>.csv.gz or <day>.csv.gz."""
    days = re.findall(r"\d{4}-\d{2}-\d{2}", path.name)
    if not days:
        raise ValueError(f"no date in file name {path.name}")
    return date.fromisoformat(days[0]), date.fromisoformat(days[-1])


def read_availability(path: Path) -> pa.Table:
    # "+08:00" offsets are parsed to the right instant; the Asia/Taipei type gives local fields back
    opts = pv.ConvertOptions(column_types=AVAILABILITY_TYPES, include_columns=list(AVAILABILITY_TYPES),
                             strings_can_be_null=False, quoted_strings_can_be_null=False)
    return pv.read_csv(path, convert_options=opts)  # the UTF-8 BOM is skipped by pyarrow


def add_day_of_week(t: pa.Table, col: str = "SrcUpdateTime") -> pa.Table:
    """0 = Sunday ... 6 = Saturday, in the column's time zone."""
    dow = pc.day_of_week(t[col], count_from_zero=True, week_start=7).cast(pa.int8())
    return t.append_column("day_of_week", dow)


def drop_exact_duplicates(t: pa.Table) -> tuple[pa.Table, int]:
    # cheap check on the key first; full rows are compared only where a key repeats
    key = pd.DataFrame({
        "uid": t["StationUID"].combine_chunks().dictionary_encode().indices.to_numpy(zero_copy_only=False),
        "ts": t["SrcUpdateTime"].cast(pa.int64()).to_numpy(zero_copy_only=False),
    })
    dup_key = key.duplicated(keep=False).to_numpy()
    if not dup_key.any():
        return t, 0
    drop = np.flatnonzero(dup_key)[t.filter(pa.array(dup_key)).to_pandas().duplicated().to_numpy()]
    keep = np.ones(len(t), dtype=bool)
    keep[drop] = False
    return t.filter(pa.array(keep)), len(drop)


def count_outside(t: pa.Table, first: date, last: date) -> int:
    local = pc.local_timestamp(t["SrcUpdateTime"])  # Taipei wall-clock time, no zone
    lo = pa.scalar(datetime.combine(first, datetime.min.time()), pa.timestamp("s"))
    hi = pa.scalar(datetime.combine(last + timedelta(days=1), datetime.min.time()), pa.timestamp("s"))
    return pc.sum(pc.or_(pc.less(local, lo), pc.greater_equal(local, hi))).as_py() or 0


def build_bike_availability(data_dir: Path, out_dir: Path, city: str, limit: int | None) -> None:
    files = sorted((data_dir / "ubike" / "availability" / city).glob("*.csv.gz"))[:limit]
    if not files:
        raise FileNotFoundError(f"no availability files for {city} in {data_dir}")
    out = out_dir / "bike_availability"
    tmp = out_dir / "bike_availability.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    writers: dict[str, pq.ParquetWriter] = {}
    rows: dict[str, int] = {}
    days: dict[str, tuple[str, str]] = {}  # week -> (first, last) local date present
    total = dropped = outside = 0
    start = time.time()
    try:
        for i, f in enumerate(files, 1):
            t, d = drop_exact_duplicates(read_availability(f))
            o = count_outside(t, *file_dates(f))
            t = add_day_of_week(t).sort_by([("StationUID", "ascending"), ("SrcUpdateTime", "ascending")])
            t = t.cast(AVAILABILITY_SCHEMA)
            # Sunday of each row's week, in Taipei time: local date minus day_of_week days
            local_day = pc.floor_temporal(pc.local_timestamp(t["SrcUpdateTime"]), unit="day")
            sunday = pc.subtract(local_day, pc.multiply(t["day_of_week"].cast(pa.int64()), 86_400_000).cast(pa.duration("ms")))
            week = pc.strftime(sunday, format="%Y-%m-%d")
            day = pc.strftime(local_day, format="%Y-%m-%d")
            for m in sorted(pc.unique(week).to_pylist()):
                sel = pc.equal(week, m)
                part = t.filter(sel)
                if m not in writers:
                    tmp.mkdir(parents=True, exist_ok=True)
                    writers[m] = pq.ParquetWriter(tmp / f"{m}.parquet", AVAILABILITY_SCHEMA, compression=COMPRESSION)
                writers[m].write_table(part, row_group_size=max(len(part), 1))
                rows[m] = rows.get(m, 0) + len(part)
                lo, hi = pc.min_max(day.filter(sel)).values()
                old = days.get(m, (lo.as_py(), hi.as_py()))
                days[m] = (min(old[0], lo.as_py()), max(old[1], hi.as_py()))
            # files are in date order: close weeks that no later file can reach
            first_day = file_dates(f)[0]
            first_week = (first_day - timedelta(days=(first_day.weekday() + 1) % 7)).isoformat()
            for m in [m for m in writers if m < first_week]:
                writers.pop(m).close()
            total, dropped, outside = total + len(t), dropped + d, outside + o
            note = (f", {d} duplicates dropped" if d else "") + (f", {o} rows outside the file's dates" if o else "")
            print(f"  [{i}/{len(files)}] {f.name}: {len(t):,} rows{note} ({time.time() - start:.0f} s)", flush=True)
    finally:
        for w in writers.values():
            w.close()
    for m in rows:  # name each file by the dates it really holds
        (tmp / f"{m}.parquet").rename(tmp / f"{days[m][0]}_{days[m][1]}.parquet")
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)  # no half-written output if interrupted
    for m in sorted(rows):
        name = f"{days[m][0]}_{days[m][1]}.parquet"
        print(f"  {name}: {rows[m]:>12,} rows {(out / name).stat().st_size / 1e6:8,.0f} MB")
    print(f"bike_availability: {total:,} rows from {len(files)} files, {dropped} duplicates dropped, "
          f"{outside} rows outside their file's dates -> {out}/")


MRT_ENTRANCE_MAX_M = 500  # farther entrances belong to stations missing from the file (assets/mrt.md)
TRTC_EXIT_SUFFIX = r"(站?出口.*|M\d+)$"  # 頂埔站出口1 -> 頂埔, 台北車站M3 -> 台北車站
NETWORK_NAMES = {"桃園捷運": "桃園機場捷運"}  # OSM spells the Airport MRT both ways (林口, 三重, 台北車站)


def haversine_m(lat1, lon1, lat2, lon2):
    """Distance in metres; broadcasts over numpy arrays."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * np.arcsin(np.sqrt(a))


def join_unique(values) -> str | None:
    vals = sorted({v for x in values if isinstance(x, str) for v in x.split(";") if v})
    return ";".join(vals) or None


def build_mrt_station(data_dir: Path, out_dir: Path, city: str, limit: int | None) -> None:
    osm = pd.read_csv(data_dir / "mrt" / "osm.csv", dtype=str)
    trtc = pd.read_csv(data_dir / "mrt" / "trtc_exits.csv", dtype=str)

    pts = osm[(osm["railway"] == "station") & (osm["network"] != "Skytrain") & osm["name"].notna()].copy()
    pts[["lat", "lon"]] = pts[["lat", "lon"]].astype(float)
    pts["network"] = pts["network"].replace(NETWORK_NAMES)
    stations = pts.groupby("name").agg(
        station_name_en=("name:en", lambda s: s.dropna().iloc[0] if s.notna().any() else None),
        station_refs=("ref", join_unique),
        network=("network", join_unique),
        station_lat=("lat", "mean"),
        station_lon=("lon", "mean"),
    ).reset_index().rename(columns={"name": "station_name"})
    stations["lines"] = stations["station_refs"].map(
        lambda r: join_unique([re.match(r"[A-Za-z]+", x).group(0) for x in r.split(";") if re.match(r"[A-Za-z]+", x)])
        if isinstance(r, str) else None)

    # TRTC exits
    trtc["station_name"] = trtc["出入口名稱"].str.replace(TRTC_EXIT_SUFFIX, "", regex=True)
    unknown = sorted(set(trtc["station_name"]) - set(stations["station_name"]))
    if unknown:
        raise ValueError(f"TRTC stations not found in OSM: {unknown}")
    t_rows = pd.DataFrame({
        "station_name": trtc["station_name"],
        "exit_name": [n[len(s):].lstrip("站") for n, s in zip(trtc["出入口名稱"], trtc["station_name"])],
        "exit_lat": trtc["緯度"].astype(float),
        "exit_lon": trtc["經度"].astype(float),
        "accessible": trtc["是否為無障礙用"].map({"是": True, "否": False}),
        "source": "trtc",
    })
    trtc_names = set(t_rows["station_name"])

    # OSM entrances of the other stations
    ent = osm[osm["railway"] == "subway_entrance"].copy()
    ent[["lat", "lon"]] = ent[["lat", "lon"]].astype(float)
    d = haversine_m(ent["lat"].to_numpy()[:, None], ent["lon"].to_numpy()[:, None],
                    pts["lat"].to_numpy()[None, :], pts["lon"].to_numpy()[None, :])
    ent["station_name"] = pts["name"].to_numpy()[d.argmin(axis=1)]
    far = d.min(axis=1) > MRT_ENTRANCE_MAX_M
    emergency = ent["name"].fillna("").str.contains("緊急")
    ent = ent[~far & ~emergency & ~ent["station_name"].isin(trtc_names)]
    o_rows = pd.DataFrame({
        "station_name": ent["station_name"],
        "exit_name": ent["name"].fillna(ent["ref"]),
        "exit_lat": ent["lat"],
        "exit_lon": ent["lon"],
        "accessible": ent["wheelchair"].map({"yes": True, "designated": True, "no": False}),
        "source": "osm_entrance",
    })

    # stations with no exit: their own point
    bare = stations[~stations["station_name"].isin(trtc_names | set(o_rows["station_name"]))]
    s_rows = pd.DataFrame({
        "station_name": bare["station_name"], "exit_name": None, "exit_lat": bare["station_lat"],
        "exit_lon": bare["station_lon"], "accessible": None, "source": "osm_station",
    })

    exits = pd.concat([t_rows, o_rows, s_rows], ignore_index=True)
    exits["accessible"] = exits["accessible"].astype("boolean")
    out_df = stations.merge(exits, on="station_name", how="right")
    out_df = out_df[["station_name", "station_name_en", "station_refs", "lines", "network", "station_lat", "station_lon",
                     "exit_name", "exit_lat", "exit_lon", "accessible", "source"]]
    out_df = out_df.sort_values(["station_name", "source", "exit_name"], na_position="first").reset_index(drop=True)
    missing = set(stations["station_name"]) - set(out_df["station_name"])
    assert not missing, missing

    out = out_dir / "mrt_station.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_parquet(out, index=False, compression=COMPRESSION)
    print(f"mrt_station: {out_df['station_name'].nunique()} stations, {len(out_df)} rows "
          f"({out_df['source'].value_counts().to_dict()}); dropped {int(far.sum())} far and {int(emergency.sum())} "
          f"emergency entrances -> {out}")


# ---------------------------------------------------------------- bike_station

STATION_KEEP = ["StationUID", "StationID", "StationNameZh_tw", "StationNameEn", "StationAddressZh_tw",
                "PositionLat", "PositionLon", "BikesCapacity"]
SCHOOL_LEVELS = ("university", "high_school", "junior_high", "elementary", "special")
# OSM features tagged school/university/college that are not places students go to study (checked 2026-12-10)
SCHOOL_EXCLUDE = re.compile(r"研究中心|(?<!神學)研究院|農場|公辦都更|植物教學醫院|司法官學院|訓練班|幹訓所|社區大學|^慎重402$")
LEVEL_RULES = [  # (regex on the name, levels); a school gets every level whose rule matches
    (re.compile(r"啟明|啟聰|特教|特殊教育"), ("special",)),
    (re.compile(r"美國學校|日僑|韓國學校|歐洲學校|外僑|國際學校"), ("elementary", "junior_high", "high_school")),
    (re.compile(r"再興學校"), ("elementary", "junior_high", "high_school")),
    (re.compile(r"中小學|國中小"), ("elementary", "junior_high")),
    (re.compile(r"國小|國民小學|小學|實小|附小"), ("elementary",)),
    (re.compile(r"國中|國民中學"), ("junior_high",)),
    (re.compile(r"高中|高級中學|高級中等|高工|高商|高職|商工|工商|家商|商職|工農|護家|女中|女高|海事|藝校|餐飲學校|"
                r"演藝學園|高級.*職業"), ("high_school",)),
    # 完全中學 / 附中 / plain 中學 teach junior and senior high; 高級中學 and 國民中學 are matched above
    (re.compile(r"完全中學|實驗中學|實中|附中|(?<!高級)(?<!國民)中學"), ("junior_high", "high_school")),
    (re.compile(r"大學|學院|專科學校|護校|神學院|研習所"), ("university",)),
]
WEATHER_MAX_ALTITUDE_M = 400
M_PER_DEG_LAT = 110_574
M_PER_DEG_LON = 111_320 * math.cos(math.radians(25.05))  # local metric projection, Taipei; error < 0.5 % here


def weather_stations(data_dir: Path, city: str) -> pd.DataFrame:
    """466920 and the C0 stations at most WEATHER_MAX_ALTITUDE_M high, in service ("option B")."""
    ws = pd.read_csv(data_dir / "weather" / "stations.csv", dtype=str)
    ws = ws[(ws["countryName"] == {"Taipei": "臺北市"}.get(city, city)) & ws["stationEndDate"].isna()]
    return ws[(ws["stationID"] == "466920")
              | (ws["stationID"].str.startswith("C0") & (ws["altitude"].astype(float) <= WEATHER_MAX_ALTITUDE_M))]


def to_xy(lat, lon):
    return np.asarray(lon, dtype=float) * M_PER_DEG_LON, np.asarray(lat, dtype=float) * M_PER_DEG_LAT


def school_levels(name: str, amenity: str) -> tuple[str, ...]:
    levels = []
    for rx, lv in LEVEL_RULES:
        if rx.search(name):
            levels += [x for x in lv if x not in levels]
    if not levels and amenity in ("university", "college"):
        levels = ["university"]
    if "special" in levels:  # 特教 schools teach several ages but form their own group
        levels = ["special"]
    return tuple(levels)


def element_geometry(e: dict):
    """Shapely geometry in metres: polygon(s) for ways/relations, a point for nodes."""
    def ring(geom):
        x, y = to_xy([p["lat"] for p in geom], [p["lon"] for p in geom])
        return list(zip(x, y))
    if e["type"] == "node":
        return Point(*ring([e])[0])
    if e["type"] == "way":
        pts = ring(e["geometry"])
        return Polygon(pts) if len(pts) >= 4 and pts[0] == pts[-1] else None
    lines = {"outer": [], "inner": []}
    for m in e.get("members", []):
        if m.get("type") == "way" and m.get("geometry"):
            lines["inner" if m.get("role") == "inner" else "outer"].append(LineString(ring(m["geometry"])))
    outer = unary_union(list(polygonize(unary_union(lines["outer"])))) if lines["outer"] else None
    if outer is None or outer.is_empty:
        return None
    if lines["inner"]:
        outer = outer.difference(unary_union(list(polygonize(unary_union(lines["inner"])))))
    return make_valid(outer)


OFFICIAL_LEVELS = {"國小": "elementary", "國中": "junior_high", "高級中等學校": "high_school", "特教學校": "special"}
NAME_NORMALISE = [  # applied in order to both OSM and official names before matching
    ("國民小學", "國小"), ("國民中學", "國中"), ("實驗高級中學", "實中"), ("女子高級中學", "女中"), ("高級中學", "高中"),
    ("高級中等學校", "高中"), ("實驗中學", "實中"), ("實驗國小", "實小"), ("實驗小學", "實小"),
    ("高級商業職業學校", "高商"), ("特殊教育學校", "特教學校"),
]
# OSM names no rule can reach -> official names (after normalising); checked by hand against both lists
SCHOOL_ALIASES = {
    "第一女中": ["北一女中"], "再興學校": ["再興中學", "再興國小"], "靜心中小學": ["靜心高中"],
    "喬治商職": ["喬治高職"], "立人國際國中小": ["立人國中", "立人國小"], "台北啟明學校": ["啟明學校"],
    "台北啟聰學校": ["啟聰學校"], "國北教大實小": ["台北教育大學附小"], "北市大附小": ["大學附小"],
}
TYPE_SUFFIX = r"(國小|國中|高中|中學|女中|實中|實小|高工|高商|高職|家商|工商|商工|特教學校|學校)$"
SUFFIX_KIND = {"國小": "primary", "實小": "primary", "國中": "junior"}  # every other suffix: "secondary"


def suffix_kind(key: str) -> str | None:
    m = re.search(TYPE_SUFFIX, key)
    return None if not m else SUFFIX_KIND.get(m.group(1), "secondary")


def school_key(name: str) -> str:
    n = name.replace("臺", "台").replace("（", "(").replace("）", ")").replace("\u3000", "").replace(" ", "")
    n = re.sub(r"\((國中部|國小部)\)$|附設高職部$", "", n)
    n = re.sub(r"^(台北市立|台北市|新北市立|新北市|國立|市立|私立|天主教)+", "", n)
    if re.match(r"^..區.+(國小|國民小學|國中|國民中學)$", n):  # 臺北市大安區龍安國民小學
        n = n[3:]
    for a, b in NAME_NORMALISE:
        n = n.replace(a, b)
    return re.sub(r"(?<![實國中])小學$", "國小", n)  # 新民小學 -> 新民國小


def official_school_levels(data_dir: Path):
    """Levels per normalised official name, and a matcher for OSM names (Taipei schools only)."""
    path = data_dir / "school" / "taipei_codes.csv"
    if not path.exists():
        raise FileNotFoundError(f"{path} missing; run scripts/fetch_school.py --sources taipei")
    off = pd.read_csv(path, dtype=str)
    off = off[off["學層別"].isin(OFFICIAL_LEVELS)]
    by_key = off.assign(key=off["學校名稱"].map(school_key), level=off["學層別"].map(OFFICIAL_LEVELS)) \
                .groupby("key")["level"].apply(set).to_dict()
    by_stem: dict[str, list[str]] = {}
    for k in by_key:
        by_stem.setdefault(re.sub(TYPE_SUFFIX, "", k), []).append(k)

    def match(name: str, rule_levels: tuple[str, ...]) -> tuple[set | None, str, list[str]]:
        k = school_key(name)
        if k in SCHOOL_ALIASES:
            keys = SCHOOL_ALIASES[k]
            return set().union(*(by_key[x] for x in keys)), "alias", keys
        if k in by_key:
            return by_key[k], "exact", [k]
        # same stem, e.g. 建國中學 ~ 建國高中, only if the levels agree with the OSM name (新興國小 is not 新興國中)
        # and the kind of name agrees (復興國小 is not 復興實中, even though 復興實中 has a 國小部)
        kind = suffix_kind(k)
        cands = [c for c in by_stem.get(re.sub(TYPE_SUFFIX, "", k), [])
                 if by_key[c] & set(rule_levels) and (kind is None or suffix_kind(c) in (None, kind))]
        if len(cands) == 1:
            return by_key[cands[0]], "stem", cands
        return None, "none", []

    return by_key, match


def load_schools(data_dir: Path) -> pd.DataFrame:
    raws = sorted((data_dir / "school" / "raw").glob("osm_*.json.gz"))
    if not raws:
        raise FileNotFoundError("no data/school/raw/osm_*.json.gz; run scripts/fetch_school.py")
    with gzip.open(raws[-1]) as f:
        elements = json.load(f)["elements"]
    by_key, match = official_school_levels(data_dir)
    rows, excluded, unclassified, how, used = [], [], [], {}, set()
    for e in elements:
        tags = e.get("tags", {})
        name = tags.get("name") or tags.get("name:zh") or ""
        if SCHOOL_EXCLUDE.search(name):
            excluded.append(name)
            continue
        levels = school_levels(name, tags.get("amenity", ""))
        official, kind, keys = match(name, levels)
        how[kind] = how.get(kind, 0) + 1
        if official:  # the official list decides K-12 levels; a university stays a university too
            used.update(keys)
            levels = tuple(sorted(official | ({"university"} & set(levels))))
        if not levels:
            unclassified.append(name or f"<no name> {e['type']} {e['id']}")
            continue
        geom = element_geometry(e)
        if geom is None or geom.is_empty:
            unclassified.append(f"{name} (no geometry)")
            continue
        for lv in levels:
            rows.append({"name": name, "level": lv, "geometry": geom,
                         "area_m2": geom.area if geom.geom_type != "Point" else np.nan})
    print(f"  schools from {raws[-1].name}: {len(elements)} elements, {len(excluded)} excluded {sorted(excluded)}")
    print(f"  not classified ({len(unclassified)}): {sorted(unclassified)}")
    print(f"  levels from the official Taipei list: {how}; official schools not found in OSM "
          f"({len(set(by_key) - used)}): {sorted(set(by_key) - used)}")
    df = pd.DataFrame(rows)
    print("  per level:", df["level"].value_counts().to_dict())
    return df


def station_versions(data_dir: Path, city: str) -> pd.DataFrame:
    """One row per run of identical station attributes; valid_from / valid_to are inclusive dates."""
    frames = []
    for f in sorted((data_dir / "ubike" / "station" / city).glob("*.csv.gz")):
        d = pd.read_csv(f, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        if "Date" not in d:  # single-day files have no Date column
            d["Date"] = file_dates(f)[0].isoformat()
        frames.append(d[["Date", *STATION_KEEP]])
    d = pd.concat(frames, ignore_index=True).drop_duplicates().sort_values(["StationUID", "Date"])
    changed = (d[STATION_KEEP] != d.groupby("StationUID")[STATION_KEEP].shift()).any(axis=1)
    d["version"] = changed.groupby(d["StationUID"]).cumsum()
    v = d.groupby(["StationUID", "version"], as_index=False).agg(
        **{c: (c, "first") for c in STATION_KEEP if c != "StationUID"},
        valid_from=("Date", "min"), valid_to=("Date", "max"))
    v["PositionLat"] = v["PositionLat"].astype(float)
    v["PositionLon"] = v["PositionLon"].astype(float)
    v["BikesCapacity"] = v["BikesCapacity"].astype("int16")
    v["valid_from"] = pd.to_datetime(v["valid_from"]).dt.date
    v["valid_to"] = pd.to_datetime(v["valid_to"]).dt.date
    return v.drop(columns="version")


def nearest_points(lat, lon, plat, plon):
    d = haversine_m(np.asarray(lat)[:, None], np.asarray(lon)[:, None], np.asarray(plat)[None, :], np.asarray(plon)[None, :])
    return d.argmin(axis=1), d.min(axis=1), d


def build_bike_station(data_dir: Path, out_dir: Path, city: str, limit: int | None) -> None:
    st = station_versions(data_dir, city)
    lat, lon = st["PositionLat"].to_numpy(), st["PositionLon"].to_numpy()
    print(f"  {st['StationUID'].nunique()} stations, {len(st)} versions "
          f"({(st.groupby('StationUID').size() > 1).sum()} stations change)")

    # MRT: nearest exit, and distinct stations with an exit within 500 m
    mrt_path = out_dir / "mrt_station.parquet"
    if not mrt_path.exists():
        raise FileNotFoundError(f"{mrt_path} missing; run --outputs mrt_station first")
    mrt = pd.read_parquet(mrt_path)
    i, dist, d = nearest_points(lat, lon, mrt["exit_lat"], mrt["exit_lon"])
    st["mrt_station_name"] = mrt["station_name"].to_numpy()[i]
    st["mrt_exit_name"] = mrt["exit_name"].to_numpy()[i]
    st["mrt_distance_m"] = dist.round(1)
    names = mrt["station_name"].to_numpy()
    st["mrt_stations_500m"] = [len(set(names[row <= 500])) for row in d]
    st["mrt_stations_500m"] = st["mrt_stations_500m"].astype("int16")

    # schools: distance to the campus outline (0 inside), per level and nearest of any level
    schools = load_schools(data_dir)
    x, y = to_xy(lat, lon)
    pts = shapely.points(x, y)
    best = pd.DataFrame(index=st.index)
    for lv in SCHOOL_LEVELS:
        s = schools[schools["level"] == lv].reset_index(drop=True)
        tree = STRtree(s["geometry"].to_numpy())
        pairs, dists = tree.query_nearest(pts, return_distance=True, all_matches=True)
        cand = pd.DataFrame({"row": pairs[0], "school": pairs[1], "dist": dists})
        cand["area"] = s["area_m2"].to_numpy()[cand["school"]]
        cand = cand.sort_values(["row", "area"], na_position="last").drop_duplicates("row")  # ties: smallest campus
        cand = cand.set_index("row").reindex(range(len(st)))
        st[f"{lv}_name"] = s["name"].to_numpy()[cand["school"].to_numpy()]
        st[f"{lv}_distance_m"] = cand["dist"].round(1).to_numpy()
        st[f"in_{lv}"] = cand["dist"].to_numpy() == 0
        st[f"{lv}_area_m2"] = cand["area"].round(0).to_numpy()
        best[lv] = st[f"{lv}_distance_m"]
    tie_area = np.column_stack([st[f"{lv}_area_m2"].fillna(np.inf) for lv in SCHOOL_LEVELS])
    dist_all = best.to_numpy()
    order = [sorted(range(len(SCHOOL_LEVELS)), key=lambda k: (dist_all[r, k], tie_area[r, k]))[0] for r in range(len(st))]
    st["school_level"] = [SCHOOL_LEVELS[k] for k in order]
    st["school_name"] = [st.at[st.index[r], f"{SCHOOL_LEVELS[k]}_name"] for r, k in enumerate(order)]
    st["school_distance_m"] = dist_all[np.arange(len(st)), order]

    # weather: nearest of 466920 + low-altitude C0 stations in service
    ws = weather_stations(data_dir, city)
    i, dist, _ = nearest_points(lat, lon, ws["latitude"].astype(float), ws["longitude"].astype(float))
    st["weather_station_id"] = ws["stationID"].to_numpy()[i]
    st["weather_station_name"] = ws["stationName"].to_numpy()[i]
    st["weather_distance_m"] = dist.round(1)
    print(f"  weather stations used: {sorted(ws['stationID'])}")

    # forecast: nearest requested grid point of scripts/fetch_weather_forecast.py
    grid = np.array(grid_points(FC_BBOX, FC_STEP))
    i, dist, _ = nearest_points(lat, lon, grid[:, 0], grid[:, 1])
    st["forecast_lat"], st["forecast_lon"] = grid[i, 0], grid[i, 1]
    st["forecast_distance_m"] = dist.round(1)

    st = st.sort_values(["StationUID", "valid_from"]).reset_index(drop=True)
    out = out_dir / "bike_station.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    st.to_parquet(out, index=False, compression=COMPRESSION)
    print(f"bike_station: {len(st)} rows, {st.shape[1]} columns -> {out}")


# ---------------------------------------------------------------- weather

WEATHER_TEXT_COLUMNS = ("StationID", "DataTime", "PeakGust_MaximumTime")
WEATHER_CODES = [  # (column name test, values that mean "no valid value"); trace rain is handled separately
    (lambda c: c in ("Precipitation_Accumulation", "PrecipitationDuration_Total"), (-9.5,)),
    (lambda c: c == "SunshineDuration_Total", (-9.7, -9.6, -9.5)),
    (lambda c: c == "GlobalSolarRadiation_Accumulation", (-9.95, -9.97, -9.91)),
    (lambda c: c.startswith("TotalCloudAmount"), (-9.7,)),
    (lambda c: "Direction" in c, (999.9,)),
]


def decode_weather(d: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    counts = {}
    out = pd.DataFrame(index=d.index)
    for c in d.columns:
        if c in WEATHER_TEXT_COLUMNS:
            out[c] = d[c]
            continue
        x = pd.to_numeric(d[c], errors="raise")
        bad = x < -90
        for test, codes in WEATHER_CODES:
            if test(c):
                bad |= x.isin(codes)
        if c in ("Precipitation_Accumulation", "PrecipitationDuration_Total"):
            trace = x == -9.8
            if c == "Precipitation_Accumulation":
                out["precipitation_trace"] = trace
            if trace.any():
                counts[f"{c} trace -> 0"] = int(trace.sum())
            x = x.mask(trace, 0.0)
        if bad.any():
            counts[f"{c} -> missing"] = int(bad.sum())
        out[c] = x.mask(bad)
    return out, counts


def build_weather(data_dir: Path, out_dir: Path, city: str, limit: int | None) -> None:
    ids = sorted(weather_stations(data_dir, city)["stationID"])
    frames = []
    for sid in ids:
        files = sorted((data_dir / "weather" / city / sid).glob("*.csv.gz"))[:limit]
        if not files:
            raise FileNotFoundError(f"no CODiS files for {sid}; run scripts/fetch_weather.py")
        frames += [pd.read_csv(f, dtype=str) for f in files]
    d = pd.concat(frames, ignore_index=True)
    flags = [c for c in d.columns if c.endswith("f") and c[:-1] in d.columns]
    d = d.drop(columns=flags)
    dup = d.duplicated(["StationID", "DataTime"]).sum()
    if dup:
        raise ValueError(f"{dup} repeated (StationID, DataTime) rows")
    w, counts = decode_weather(d)
    # end of the hour; CODiS writes the last hour of a day as 23:59
    w.insert(2, "time", pd.to_datetime(w["DataTime"]).dt.ceil("h").dt.tz_localize(TZ))
    w = w.sort_values(["StationID", "time"]).reset_index(drop=True)

    expected = pd.date_range(w["time"].min(), w["time"].max(), freq="h")
    per = w.groupby("StationID")["time"].nunique()
    out = out_dir / "weather.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    w.to_parquet(out, index=False, compression=COMPRESSION)
    print(f"  stations {ids}; {len(flags)} flag columns dropped; hours {w['time'].min()} .. {w['time'].max()}")
    print(f"  hours per station: {per.to_dict()} (full range: {len(expected)})")
    print(f"  decoded: {counts}")
    print(f"weather: {len(w):,} rows, {w.shape[1]} columns -> {out}")


# ---------------------------------------------------------------- weather_forecast

FC_MODEL = "ecmwf_ifs"
FC_FIRST_RUN_DAY, FC_LAST_RUN_DAY = "2025-11-29", "2026-11-29"  # the day before the bike period, so its first hours
FC_RUN_HOURS = (0, 6, 12, 18)                                   # have an earlier run


def build_weather_forecast(data_dir: Path, out_dir: Path, city: str, limit: int | None) -> None:
    src = data_dir / "weather_forecast" / FC_MODEL
    expected = [pd.Timestamp(f"{d:%Y-%m-%d}T{h:02d}") for d in pd.date_range(FC_FIRST_RUN_DAY, FC_LAST_RUN_DAY)
                for h in FC_RUN_HOURS]
    have = {pd.Timestamp(f.name.removesuffix("Z.csv.gz")): f for f in src.glob("*/*Z.csv.gz")}
    files = [have[r] for r in expected if r in have][:limit]
    missing = [r for r in expected if r not in have]
    if not files:
        raise FileNotFoundError(f"no forecast runs in {src}; run scripts/fetch_weather_forecast.py")

    fc = pd.concat([pd.read_csv(f, dtype={"run_utc": str, "time": str}) for f in files], ignore_index=True)
    fc["run_utc"] = pd.to_datetime(fc["run_utc"]).dt.tz_localize("UTC")
    fc["time"] = pd.to_datetime(fc["time"]).dt.tz_localize(TZ)
    fc["run_time"] = fc["run_utc"].dt.tz_convert(TZ)
    fc["lead_h"] = ((fc["time"] - fc["run_time"]) / pd.Timedelta(hours=1)).astype("int8")
    key = ["run_utc", "requested_latitude", "requested_longitude", "time"]
    dup = fc.duplicated(key).sum()
    if dup:
        raise ValueError(f"{dup} repeated {key} rows")
    fc = fc.sort_values(key).reset_index(drop=True)

    shape = fc.groupby("run_utc").agg(points=("requested_latitude", "size"))["points"].value_counts()
    out = out_dir / "weather_forecast.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    fc.to_parquet(out, index=False, compression=COMPRESSION)
    print(f"  runs {len(files)} of {len(expected)} expected ({FC_FIRST_RUN_DAY} .. {FC_LAST_RUN_DAY}); rows per run {shape.to_dict()}")
    print(f"  lead_h {fc['lead_h'].min()}..{fc['lead_h'].max()}; points {fc.groupby(['requested_latitude', 'requested_longitude']).ngroups}")
    if missing:
        runs = pd.Series(missing)
        spans = (runs.diff() != pd.Timedelta(hours=6)).cumsum()
        text = ", ".join(f"{g.iloc[0]:%Y-%m-%dT%H}Z" + (f"..{g.iloc[-1]:%Y-%m-%dT%H}Z ({len(g)})" if len(g) > 1 else "")
                         for _, g in runs.groupby(spans))
        print(f"  MISSING {len(missing)} runs: {text}")
    else:
        print("  no missing runs")
    print(f"weather_forecast: {len(fc):,} rows, {fc.shape[1]} columns -> {out}")


BUILDERS = {"bike_availability": build_bike_availability, "mrt_station": build_mrt_station,
            "bike_station": build_bike_station, "weather": build_weather,
            "weather_forecast": build_weather_forecast}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--outputs", nargs="+", choices=list(BUILDERS), default=list(BUILDERS))
    p.add_argument("--city", default="Taipei")
    p.add_argument("--data_dir", type=Path, default=DATA_DIR)
    p.add_argument("--out_dir", type=Path, default=OUT_DIR)
    p.add_argument("--limit", type=int, help="use only the first N input files (for testing)")
    args = p.parse_args()
    for name in args.outputs:
        BUILDERS[name](args.data_dir, args.out_dir, args.city, args.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
