"""Schema graphs of the raw datasets (style of a textbook relational schema).

PK underlined + bold, FK italic with "(FK)"; FK arrows are orthogonal, leave the FK row (dot) and end on the
referenced PK row (arrowhead), coloured by the referenced table. Grey dashed lines are joins without a key
(spatial nearest station, time window). Small grey tags on the right say which CODiS station types return a column.

Run:  python scripts/schema_graph.py   ->  assets/figures/{ubike,weather,overview}_schema.{png,pdf}
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Polygon, Rectangle
from matplotlib.textpath import TextToPath

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "figures"

# ================================================================ schema
# rows: (column, role, tag); role in pk | pkfk | fk | "" | note
# Row order is for drawing (fewer crossings), not the file's column order.
TABLES = {
    "BikeAvailability": [
        ("StationUID", "pkfk", ""),
        ("SrcUpdateTime", "pk", ""),
        ("StationID", "", ""),
        ("ServiceStatus", "", ""),
        ("ServiceType", "", ""),
        ("AvailableRentBikes", "", ""),
        ("AvailableReturnBikes", "", ""),
        ("GeneralBikes", "", ""),
        ("ElectricBikes", "", ""),
        ("UpdateTime", "", ""),
    ],
    "BikeStation": [
        ("Date", "pk", "multi-day files"),
        ("StationUID", "pk", ""),
        ("StationID", "", ""),
        ("AuthorityID", "", ""),
        ("StationNameZh_tw", "", ""),
        ("StationNameEn", "", ""),
        ("PositionLat", "", ""),
        ("PositionLon", "", ""),
        ("GeoHash", "", ""),
        ("StationAddressZh_tw", "", ""),
        ("StationAddressEn", "", ""),
        ("StopDescription", "", ""),
        ("BikesCapacity", "", ""),
        ("LocationCity", "", ""),
        ("LocationCityCode", "", ""),
        ("LocationTown", "", ""),
        ("LocationTownCode", "", ""),
    ],
    "WeatherHourly": [
        ("StationID", "pkfk", "all"),
        ("DataTime", "pk", "all"),
        ("StationPressure_Instantaneous", "", "all"),
        ("SeaLevelPressure_Instantaneous", "", "46 C2"),
        ("AirTemperature_Instantaneous", "", "all"),
        ("AirTemperature_Maximum / _Minimum", "", "C2"),
        ("DewPointTemperature_Instantaneous", "", "46 C2"),
        ("RelativeHumidity_Instantaneous", "", "all"),
        ("WindSpeed_Mean", "", "all"),
        ("WindSpeed_TenMinutelyMaximum", "", "46 C2"),
        ("WindDirection_Mean", "", "all"),
        ("WindDirection_TenMinutelyMaximum", "", "46 C2"),
        ("PeakGust_Maximum", "", "all"),
        ("PeakGust_Direction", "", "all"),
        ("PeakGust_MaximumTime", "", "C0 C1"),
        ("Precipitation_Accumulation", "", "all"),
        ("Precipitation_MeltFlag", "", "C0 C1"),
        ("PrecipitationDuration_Total", "", "46 C2"),
        ("SunshineDuration_Total", "", "all"),
        ("GlobalSolarRadiation_Accumulation", "", "all"),
        ("Visibility_Instantaneous", "", "46 C2"),
        ("Visibility_AutoMean", "", "46"),
        ("UVIndex_Accumulation", "", "46 C2"),
        ("TotalCloudAmount_Instantaneous", "", "46"),
        ("TotalCloudAmount_SatRetrieved", "", "46"),
        ("SoilTemperatureAt{0,5,10,20,50,100}cm_Instantaneous", "", "all"),
        ("SoilTemperatureAt30cm_Instantaneous", "", "46 C2"),
        ("+ <column>f : flag of each value column", "note", ""),
    ],
    "WeatherStations": [
        ("stationID", "pk", ""),
        ("stationAttribute", "", ""),
        ("stationName", "", ""),
        ("altitude", "", ""),
        ("latitude", "", ""),
        ("longitude", "", ""),
        ("countryName", "", ""),
        ("address", "", ""),
        ("area", "", ""),
        ("stationStartDate", "", ""),
        ("stationEndDate", "", ""),
        ("webRemark", "", ""),
        ("extend.mainPic", "", ""),
        ("log", "", ""),
    ],
}
TITLES = {
    "BikeAvailability": "availability/<City>/*.csv.gz",
    "BikeStation": "station/<City>/*.csv.gz",
    "WeatherHourly": "<City>/<StationID>/*.csv.gz",
    "WeatherStations": "stations.csv",
}
COLOR = {
    "BikeStation": "#2f855a",
    "WeatherStations": "#2b6cb0",
}
JOIN_COLOR = "#718096"

# (src table, src column, dst table, dst column, kind, label)
FK_UBIKE = [("BikeAvailability", "StationUID", "BikeStation", "StationUID", "fk", "")]
FK_WEATHER = [("WeatherHourly", "StationID", "WeatherStations", "stationID", "fk", "")]
JOINS = [
    ("BikeStation", "PositionLat", "WeatherStations", "latitude", "join", "nearest station"),
    ("BikeStation", "PositionLon", "WeatherStations", "longitude", "join", ""),
    ("BikeAvailability", "SrcUpdateTime", "WeatherHourly", "DataTime", "join", "hour ending at DataTime"),
]
FIGURES = {
    "ubike_schema": (["BikeAvailability", "BikeStation"], FK_UBIKE, "YouBike (TDX historical)  data/ubike/"),
    "weather_schema": (["WeatherHourly", "WeatherStations"], FK_WEATHER, "Weather (CWA CODiS)  data/weather/"),
    "overview_schema": (
        ["BikeAvailability", "BikeStation", "WeatherStations", "WeatherHourly"],
        FK_UBIKE + FK_WEATHER + JOINS,
        "Datasets and how they join",
    ),
}

# ================================================================ geometry
RH, HEAD, SUB = 0.36, 0.44, 0.30
GAP = 2.6
TOP_LANE = 1.1
FONT = "DejaVu Sans"
AH = 0.09
SCALE = 0.62  # inches per data unit (axes fill the figure, aspect equal)
_T2P = TextToPath()


def text_w(s, size, family=FONT, weight="normal", style="normal"):
    """Width of a text in data units."""
    prop = FontProperties(family=family, size=size, weight=weight, style=style)
    w, _, _ = _T2P.get_text_width_height_descent(s, prop, ismath=False)
    return w / 72 / SCALE


def width(t):
    ws = []
    for c, role, tag in TABLES[t]:
        if role in ("pk", "pkfk"):
            w = text_w(c, 11, weight="bold", style="italic" if role == "pkfk" else "normal")
        elif role == "note":
            w = text_w(c, 9.5, style="italic")
        else:
            w = text_w(c, 11, style="italic" if role == "fk" else "normal")
        if role in ("fk", "pkfk"):
            w += 0.08 + text_w("(FK)", 8.5)
        if tag:
            w += 0.3 + text_w(tag, 8.5)
        ws.append(w + 0.24)
    ws.append(text_w(t, 12, weight="bold") + 0.4)
    ws.append(text_w(TITLES[t], 8.5, family="DejaVu Sans Mono") + 0.3)
    return max(ws)


def height(t):
    return HEAD + SUB + RH * len(TABLES[t])


class Layout:
    def __init__(self, order):
        self.order = order
        self.x, x = {}, 0.0
        for t in order:
            self.x[t] = x
            x += width(t) + GAP
        self.right_edge = x - GAP

    def left(self, t):
        return self.x[t]

    def right(self, t):
        return self.x[t] + width(t)

    def row_y(self, t, c):
        i = [n for n, _, _ in TABLES[t]].index(c)
        return -HEAD - SUB - RH * (i + 0.5)

    def route(self, edges):
        """Orthogonal paths; adjacent tables use the gap between them, others go over the top (left to right)."""
        lanes: dict[tuple, list] = {}
        for e in edges:
            src, _, dst, _, _, _ = e
            i, j = self.order.index(src), self.order.index(dst)
            gap = min(i, j) if abs(i - j) == 1 else ("top", i, j)
            lanes.setdefault(gap, []).append(e)
        paths = {}
        for gap, es in lanes.items():
            for k, e in enumerate(es):
                src, sc, dst, dc, _, _ = e
                ys, yd = self.row_y(src, sc), self.row_y(dst, dc)
                if not isinstance(gap, tuple):
                    a = self.right(self.order[gap])
                    b = self.left(self.order[gap + 1])
                    lx = a + (b - a) * (k + 1) / (len(es) + 1)
                    sx = self.right(src) if self.order.index(src) == gap else self.left(src)
                    dx = self.left(dst) if self.order.index(dst) == gap + 1 else self.right(dst)
                    paths[e] = [(sx, ys), (lx, ys), (lx, yd), (dx, yd)]
                else:
                    # leave and enter on the outer sides so the line crosses no FK arrow in the gaps
                    sx, dx = self.left(src), self.right(dst)
                    x1 = sx - 0.35 * (k + 1)
                    x2 = dx + 0.35 * (k + 1)
                    yt = TOP_LANE + 0.3 * k
                    paths[e] = [(sx, ys), (x1, ys), (x1, yt), (x2, yt), (x2, yd), (dx, yd)]
        return paths


def draw(name, order, edges, title):
    L = Layout(order)
    paths = L.route(edges)
    bottom = -max(height(t) for t in order)
    has_top = any(len(p) > 4 for p in paths.values())
    x0, x1 = -0.8, L.right_edge + 0.8
    y0, y1 = bottom - 0.5, (TOP_LANE + 0.9) if has_top else 0.9
    fig = plt.figure(figsize=((x1 - x0) * SCALE, (y1 - y0) * SCALE))
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    ax.text(-0.6, (TOP_LANE + 0.6) if has_top else 0.6, title, fontsize=13, fontweight="bold", family=FONT,
            color="#2d3748", va="center")

    def extent(txt):
        return txt.get_window_extent(renderer).transformed(ax.transData.inverted())

    for t in order:
        l, w, h = L.left(t), width(t), height(t)
        ax.add_patch(Rectangle((l, -h), w, h, fc="white", ec="#2d3748", lw=1.3, zorder=3))
        ax.add_patch(Rectangle((l, -HEAD), w, HEAD, fc="#2d3748" if t in COLOR else "#4a5568",
                               ec="#2d3748", lw=1.3, zorder=4))
        ax.text(l + w / 2, -HEAD / 2, t, ha="center", va="center", color="white", fontsize=12,
                fontweight="bold", family=FONT, zorder=5)
        ax.add_patch(Rectangle((l, -HEAD - SUB), w, SUB, fc="#edf2f7", ec="#2d3748", lw=1.0, zorder=4))
        ax.text(l + w / 2, -HEAD - SUB / 2, TITLES[t], ha="center", va="center", color="#4a5568", fontsize=8.5,
                family="DejaVu Sans Mono", zorder=5)
        for i, (c, role, tag) in enumerate(TABLES[t]):
            y, x = -HEAD - SUB - RH * (i + 0.5), l + 0.12
            if role in ("pk", "pkfk"):
                kw = dict(fontweight="bold", style="italic" if role == "pkfk" else "normal")
                txt = ax.text(x, y, c, va="center", fontsize=11, family=FONT, zorder=5, **kw)
                bb = extent(txt)
                ax.plot([bb.x0, bb.x1], [y - 0.13, y - 0.13], color="black", lw=1.1, zorder=5)
                if role == "pkfk":
                    ax.text(bb.x1 + 0.08, y, "(FK)", va="center", fontsize=8.5, color="#718096", family=FONT, zorder=5)
            elif role == "fk":
                txt = ax.text(x, y, c, va="center", fontsize=11, style="italic", family=FONT, zorder=5)
                ax.text(extent(txt).x1 + 0.08, y, "(FK)", va="center", fontsize=8.5, color="#718096", family=FONT,
                        zorder=5)
            elif role == "note":
                ax.text(x, y, c, va="center", fontsize=9.5, style="italic", color="#718096", family=FONT, zorder=5)
            else:
                ax.text(x, y, c, va="center", fontsize=11, color="#4a5568", family=FONT, zorder=5)
            if tag:
                ax.text(l + w - 0.12, y, tag, va="center", ha="right", fontsize=8.5, color="#a0aec0", family=FONT,
                        zorder=5)

    for e, pts in paths.items():
        _, _, dst, _, kind, label = e
        xs, ys = zip(*pts)
        if kind == "fk":
            col = COLOR.get(dst, "#4a5568")
            (x1, _), (x2, y2) = pts[-2], pts[-1]
            d = 1 if x2 > x1 else -1
            ax.plot(list(xs[:-1]) + [x2 - d * 2 * AH], list(ys[:-1]) + [y2], color=col, lw=1.5,
                    solid_joinstyle="miter", zorder=2)
            ax.add_patch(Polygon([(x2, y2), (x2 - d * 2 * AH, y2 + AH), (x2 - d * 2 * AH, y2 - AH)],
                                 closed=True, color=col, zorder=6))
            ax.plot([pts[0][0]], [pts[0][1]], "o", ms=3.5, color=col, zorder=6)
        else:
            ax.plot(xs, ys, color=JOIN_COLOR, lw=1.3, ls=(0, (4, 3)), zorder=2)
            ax.plot([xs[0], xs[-1]], [ys[0], ys[-1]], "o", ms=3.5, color=JOIN_COLOR, zorder=6)
            if label:
                if len(pts) > 4:  # over the top: label on the top lane
                    lx, ly, va = (pts[2][0] + pts[3][0]) / 2, pts[2][1] + 0.12, "bottom"
                    ha = "center"
                else:  # label above the upper horizontal segment, next to the destination
                    lx, ly, va, ha = pts[3][0] - 0.1, pts[3][1] + 0.08, "bottom", "right"
                ax.text(lx, ly, label, ha=ha, va=va, fontsize=9, style="italic", color=JOIN_COLOR,
                        family=FONT, zorder=6, bbox=dict(fc="white", ec="none", pad=1.0))

    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{name}.png", dpi=200, bbox_inches="tight", facecolor="white")
    fig.savefig(OUT / f"{name}.pdf", bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"wrote {OUT / name}.png/.pdf")


def main():
    for name, (order, edges, title) in FIGURES.items():
        draw(name, order, edges, title)


if __name__ == "__main__":
    main()
