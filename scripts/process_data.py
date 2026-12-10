"""Build the processed datasets in data/processed/ (Parquet, zstd).

Planned outputs:
  bike_availability/          done   every availability record + day_of_week, one file per week
  bike_station.parquet        todo   one row per station + nearest MRT exit, school, weather station, forecast point
  mrt_station.parquet         done   one row per MRT exit / entrance
  weather.parquet             todo   CODiS 466920 + low-altitude C0 stations, decoded
  weather_forecast.parquet    todo   all ECMWF IFS runs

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

The raw files are never changed. Run from the project root:
  python scripts/process_data.py                                  # all outputs
  python scripts/process_data.py --outputs mrt_station
  python scripts/process_data.py --limit 2 --out_dir /tmp/test     # quick test on the first 2 files
"""

import argparse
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


BUILDERS = {"bike_availability": build_bike_availability, "mrt_station": build_mrt_station}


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
