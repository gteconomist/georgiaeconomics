"""Build data/ga_county_shapes.json — pre-projected SVG outlines of Georgia's 159 counties.

The home-page map (assets/home.js) draws the state as plain inline SVG instead of
loading Plotly, so the page needs the county outlines as ready-made SVG path
strings. This script projects the public-domain Census county boundaries (the
same FIPS-keyed GeoJSON maps.js already uses) onto a fixed 520-unit-wide canvas
and writes one small static file.

County boundaries do not change, so this is NOT part of any nightly workflow —
run it by hand only if the canvas size or the source file ever needs to change:

    python3 scripts/build_county_shapes.py            # downloads the GeoJSON
    python3 scripts/build_county_shapes.py local.json # or reads a local copy

Deterministic output.
"""
from __future__ import annotations

import json
import math
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SRC = "https://raw.githubusercontent.com/plotly/datasets/master/geojson-counties-fips.json"

WIDTH = 520
LON0, LON1, LAT0, LAT1 = -85.62, -80.83, 30.34, 35.01   # Georgia bounding box, padded
_K = math.cos(math.radians(32.7))                        # equirectangular, true at mid-state
_SX = WIDTH / ((LON1 - LON0) * _K)
HEIGHT = round((LAT1 - LAT0) * _SX)

# Metro anchor cities, labelled on the map (name, lon, lat).
CITIES = [
    ("Atlanta", -84.39, 33.75), ("Savannah", -81.10, 32.08), ("Augusta", -81.97, 33.47),
    ("Columbus", -84.99, 32.46), ("Macon", -83.63, 32.84), ("Athens", -83.38, 33.96),
    ("Albany", -84.16, 31.58), ("Valdosta", -83.28, 30.83),
]


def _xy(lon, lat):
    return (lon - LON0) * _K * _SX, (LAT1 - lat) * _SX


def _path(geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    d = []
    for poly in polys:
        for ring in poly:
            pts, last = [], None
            for lon, lat in ring:
                x, y = _xy(lon, lat)
                p = (round(x, 1), round(y, 1))
                if p != last:
                    pts.append(p)
                    last = p
            d.append("M" + "L".join(f"{x:g},{y:g}" for x, y in pts) + "Z")
    return "".join(d)


def main(argv) -> int:
    if argv:
        geo = json.loads(Path(argv[0]).read_text())
    else:
        with urllib.request.urlopen(SRC, timeout=60) as r:
            geo = json.load(r)
    index = json.loads((DATA / "county_index.json").read_text())["counties"]
    shapes = {}
    for f in geo["features"]:
        fips = f["id"]
        if not fips.startswith("13") or fips not in index:
            continue
        shapes[fips] = {"n": index[fips]["name"], "s": index[fips]["slug"], "d": _path(f["geometry"])}
    if len(shapes) != 159:
        print(f"build_county_shapes: expected 159 counties, got {len(shapes)}")
        return 1
    cities = []
    for name, lon, lat in CITIES:
        x, y = _xy(lon, lat)
        cities.append({"n": name, "x": round(x / WIDTH * 100, 1), "y": round(y / HEIGHT * 100, 1)})
    payload = {
        "_note": "Pre-projected SVG outlines of Georgia counties for the home-page map; built by scripts/build_county_shapes.py from Census county boundaries.",
        "w": WIDTH, "h": HEIGHT, "cities": cities,
        "counties": dict(sorted(shapes.items())),
    }
    (DATA / "ga_county_shapes.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"build_county_shapes: wrote {len(shapes)} counties -> data/ga_county_shapes.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
