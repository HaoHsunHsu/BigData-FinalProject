# MRT dataset (`data/mrt/`)

Locations of MRT and light-rail stations and their exits in the Taipei area, for the *Geo & MRT* feature layer
(distance to the nearest MRT, number of MRT stations within 500 m, MRT-adjacent vs not). The data is static: it
changes only when stations or exits open, so one snapshot is enough unless a station opened during the period
you model (the files have no reliable opening dates). Files hold the sources **as served**. Matching exits to
stations, filtering and distances belong to processing (see `notebooks/mrt.ipynb` for a preview).

![MRT schema](figures/mrt_schema.png)

How it joins to the YouBike data: [overview](figures/overview_schema.png) and [ubike.md](ubike.md).

## Fetching

```
python scripts/fetch_mrt.py                    # both sources
python scripts/fetch_mrt.py --sources trtc     # data.taipei exits only
```

No API key is needed. TDX also has metro stations and exits (`/api/basic/v2/Rail/Metro/{Station,StationExit}/{TRTC,NTMC,TYMC}`),
but it needs a key, so it is not used (and not tested).

| Source | Coverage | Content |
|---|---|---|
| `trtc`: data.taipei 臺北捷運車站出入口座標 ([data.gov.tw/dataset/128428](https://data.gov.tw/dataset/128428)), published by Taipei Rapid Transit Corp. | Every Taipei Metro station and all 14 Circular line stations. No Sanying line, light rail or Airport MRT | 390 exits, 119 station names (official) |
| `osm`: OpenStreetMap via the Overpass API, bounding box 24.80–25.30 N, 121.15–121.70 E | Every operator: Taipei Metro, New Taipei Metro (Circular, Danhai LRT, Ankeng LRT, Sanying), Taoyuan Metro (Airport MRT) | 185 stations and 533 entrances (crowd-sourced) |

| Path | Content |
|---|---|
| `trtc_exits.csv` | The data.taipei CSV converted from Big5 (cp950) to UTF-8. Values and columns unchanged |
| `raw/trtc_exits_<date>.csv.gz` | The downloaded Big5 file, byte for byte |
| `osm.csv` | One row per OSM element (stations and entrances), every tag as a column |
| `raw/osm_<date>.json.gz` | The Overpass response, byte for byte |

The CSVs are overwritten on each run. Raw files are kept per fetch date. The committed snapshot is from 2026-12-04.
Overpass servers are often busy (HTTP 502/504). The script retries and then tries the next of three servers.

## `trtc_exits.csv`

One row per exit. Coordinates are WGS84.

| Column | Meaning | Example |
|---|---|---|
| `項次` | Row number | `1` |
| `出入口名稱` | Exit name: `<station>站出口<n>`, or `台北車站M<n>` for Taipei Main's underground exits | `頂埔站出口1` |
| `出入口編號` | Exit number within the station | `1` |
| `經度` | Longitude | `121.4183364` |
| `緯度` | Latitude | `24.9593267` |
| `是否為無障礙用` | Accessible exit (elevator / ramp): `是` yes, `否` no | `是` (195 of 390) |

There is no station ID. The station name comes from the exit name (strip `站出口…` or `M<n>`). With that rule
all 390 exits are nearest to the OSM station with the same name (median 68 m, max 267 m).

## `osm.csv`

Stations (`railway=station`, with `station=subway` or `light_rail`) and entrances (`railway=subway_entrance`)
in one table. The first four columns are added by the fetcher. The rest are OSM tags with their exact text. A tag
an element does not have is an empty cell. There are 125 columns, mostly name translations (`name:ja`, `name:nan-…`).
OSM data is © OpenStreetMap contributors, licensed under the [ODbL](https://opendatacommons.org/licenses/odbl/).

| Column | Meaning | Filled (stations / entrances) |
|---|---|---|
| `osm_type`, `osm_id` | OSM element (`node` or `way`); together the key | all |
| `lat`, `lon` | WGS84; for a `way`, its centre | all |
| `railway` | `station` or `subway_entrance` | all |
| `station` | `subway` (158) or `light_rail` (27, including 4 Skytrain) | stations only |
| `name`, `name:en` | Station name; entrance name such as `6號出口 (國家圖書館)` | 184/185, 341/533 |
| `ref` | Station code with the line prefix (`BL02`, `G08`, `A20`, …), `;` between codes at some transfer stations (`R10;BL12`); entrance number for entrances | 182/185, 437/533 |
| `operator` | Operator company (see below) | 180/185, none |
| `network` | `臺北捷運`, `新北捷運`, `桃園機場捷運` / `桃園捷運`, `Skytrain` | 183/185, none |
| `wikidata` | Wikidata ID of the station | 178/185 |
| `wheelchair` | `yes` / `no` / `limited` / `designated` | 96/185, 311/533 |

Stations per operator: 臺北大眾捷運股份有限公司 109, 新北捷運公司 39, 新北大眾捷運股份有限公司 9,
桃園大眾捷運股份有限公司 22, 台北捷運 1, none 5.

## Things to handle in processing

- **Not MRT:** the four `network=Skytrain` stations (第一航廈 / 第二航廈, the airport people mover) and one
  unnamed `way` station. Drop them.
- **Operator spelling:** New Taipei Metro is both `新北捷運公司` and `新北大眾捷運股份有限公司`. One Taipei Metro
  station (廣慈/奉天宮) says `台北捷運`. Use `network` or `ref` prefixes to group by system or line.
- **Repeated names:** 11 MRT names appear twice (13 with the Skytrain). They are transfer stations mapped once per
  operator (板橋, 大坪林, 台北車站, …) or per line (南港展覽館). Count stations by name when "stations within 500 m" should
  treat a transfer hub as one station.
- **Entrances have no station:** assign each to its nearest station. Eight are more than 500 m from any station:
  entrances whose own station is not in the file (five named `LG09`/`LG10`, two near 陶瓷老街) and one railway
  entrance tagged as a subway entrance (汐科). Drop those. The others are all within 365 m, so cut at 500 m:
  300 m would also drop entrances around 北門, 西門 and 台北車站. A few are emergency exits (緊急出口 in `name`).
- **Exits in both files:** Taipei Metro and Circular line exits can appear in `trtc_exits.csv` and `osm.csv`. That
  does not matter for nearest-distance features. To count exits, use `trtc_exits.csv` for those lines and OSM
  entrances for the rest.
- **Distances:** use haversine distances in metres on WGS84 coordinates (YouBike `PositionLat` / `PositionLon`).
  In the 2026-11-29 Taipei station list, 33 % of YouBike stations are within 300 m of an MRT exit or station and
  60 % within 500 m.

## Sources

- data.taipei / data.gov.tw dataset 128428, metadata updated 2026-10-13, retrieved 2026-12-04.
- OpenStreetMap, Overpass API (`overpass-api.de` and mirrors), retrieved 2026-12-04.
- Checks and numbers above: `notebooks/mrt.ipynb` on the 2026-12-04 snapshot.
