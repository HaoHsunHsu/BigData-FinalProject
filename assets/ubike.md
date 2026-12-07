# YouBike dataset (`data/ubike/`)

Historical YouBike station status and station info for a city, from TDX (Transport Data eXchange, MOTC).
Files are the TDX CSV responses as served; nothing is cleaned. Cleaning belongs to the processing step.

![YouBike schema](figures/ubike_schema.png)

How it joins to the weather and MRT data: [overview](figures/overview_schema.png), [weather.md](weather.md) and [mrt.md](mrt.md).

## Fetching

```
python scripts/fetch_ubike.py --start_day 2026-06-01 --end_day 2026-06-07 --days_per_file 7
```

- Source: TDX Historical API (`https://tdx.transportdata.tw/api/historical/v2/Historical/Bike/...`), CSV format.
  Needs `TDX_CLIENT_ID` / `TDX_CLIENT_SECRET` in `.env`.
- Free tier: 5 requests per minute per key (the script waits 12.5 s between requests).
- The historical data is updated daily at 08:00, up to yesterday. TDX's catalogue lists Taipei availability
  from 2023-12-10 and Taipei station data from 2024-01-02.

| Path | Content |
|---|---|
| `availability/<City>/<start>_<end>.csv.gz` | `Bike/Availability/{City}` for those days (one request per 7 days) |
| `station/<City>/<start>_<end>.csv.gz` | `Bike/Station/Date/{date}/City/{City}`, one request per day, concatenated |

A file of a single day is named `<day>.csv.gz`. Files are UTF-8 with a BOM, as TDX sends them. When a file holds
several days, only the first header line is kept, and **station** files get an extra leading `Date` column (the
requested date), because every day repeats every station. Availability files need no such column: every row has
its own timestamp.

## `availability`: station status snapshots

One row per station per source update. Key: (`StationUID`, `SrcUpdateTime`), unique in the data checked.

| Column | Type | Meaning | Notes |
|---|---|---|---|
| `StationUID` | str | Station unique ID = authority code + `StationID` (e.g. `TPE500101001`) | FK to `station.StationUID` |
| `StationID` | str/int | Station code within the operator | Read as `str` so codes keep their exact form |
| `ServiceStatus` | str | Service status. TDX codes: `0` = 停止營運 (stopped), `1` = 正常營運 (normal), `2` = 暫停營運 (suspended) | **Mixed form in the data**: the text `正常營運` (= code 1) for most rows, and the code `2` for some (20 of 571,093 rows in 2025-12-07..13) |
| `ServiceType` | str | System type. TDX codes: `1` = YouBike1.0, `2` = YouBike2.0, `3` = Moovo | Text `YouBike2` in all rows checked |
| `AvailableRentBikes` | int | Bikes available to rent | Equals `GeneralBikes + ElectricBikes` in every row checked (not a documented rule) |
| `AvailableReturnBikes` | int | Free docks (bikes that can be returned) | |
| `SrcUpdateTime` | ISO 8601, `+08:00` | When the operator's platform updated the record | The observation time to use |
| `UpdateTime` | ISO 8601, `+08:00` | When TDX updated the record | Usually ~34 s after `SrcUpdateTime` (median). It can be −1 s to hours later |
| `GeneralBikes` | int | Rentable regular bikes | `AvailableRentBikesDetail.GeneralBikes` in TDX JSON |
| `ElectricBikes` | int | Rentable e-assist bikes | `AvailableRentBikesDetail.ElectricBikes` in TDX JSON |

Snapshot timing is not documented by TDX. The live source refreshes every minute, but the stored rows are
irregular. Between consecutive rows of one station the gap is 3 min (25th percentile), 10 min (median) and
30 min (75th percentile) in 2025-12-07..13. Rows are **not sorted** by time.

## `station`: station info per day

One row per station per requested date. Key: (`Date`, `StationUID`), or `StationUID` alone in a single-day
file. Taipei has 1,708 stations per day in 2025-12.

| Column | Type | Meaning | Notes |
|---|---|---|---|
| `Date` | date | The date requested (added by the fetcher) | Only in multi-day files |
| `StationUID` | str | Station unique ID | PK (with `Date`) |
| `StationID` | str/int | Station code | |
| `AuthorityID` | str | Managing authority code | `TPE` for Taipei |
| `StationNameZh_tw` / `StationNameEn` | str | Station name, Chinese / English | Prefixed `YouBike2.0_` |
| `PositionLat` / `PositionLon` | float | Latitude / longitude, **WGS84** | Use for the nearest-weather-station join |
| `GeoHash` | str | Geohash of the position (9 chars) | |
| `StationAddressZh_tw` / `StationAddressEn` | str | Address, Chinese / English | |
| `StopDescription` | str | Station description | Empty in Taipei data |
| `BikesCapacity` | int | Total docks (bikes the station can hold) | Changes over time: use the row of the same `Date` |
| `LocationCity` / `LocationCityCode` | str | City the station lies in, and its code | Empty in Taipei data |
| `LocationTown` / `LocationTownCode` | str | Township the station lies in, and its code | Empty in Taipei data |

## Things to handle in processing

- `ServiceStatus`: map the text label and the code to one form (`正常營運` → 1). `2` means suspended.
- Sort availability by `StationUID`, `SrcUpdateTime`. Rows are irregular: resample to the time grid you need.
- Join station info on `StationUID` **and the date**: capacity and positions can change between days.

## Sources

- TDX Historical Bike API spec (CSV schemas, `ServiceStatus`/`ServiceType` codes, field definitions):
  https://tdx.transportdata.tw/webapi/File/Swagger/V3/32ed55ef-5e29-4cb2-9513-092906a95ef4
- TDX Basic Bike API spec (`ServiceStatus = 2` suspended):
  https://tdx.transportdata.tw/webapi/File/Swagger/V3/2cc9b888-a592-496f-99de-9ab35b7fb70d
- TDX service catalogue (coverage dates, update frequency): https://tdx.transportdata.tw/data-service
- TDX pricing (rate limits): https://tdx.transportdata.tw/pricing
- Figures from our own data (`2025-12-07_2025-12-13` files), checked 2026-12-03.
