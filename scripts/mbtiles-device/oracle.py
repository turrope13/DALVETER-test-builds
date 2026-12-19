#!/usr/bin/env python3
"""Internal DALVETER opaque-PNG MBTiles screenshot oracle; requires Pillow.
Pass observed Canvas bounds (physical pixels, right/bottom exclusive), zoom and
the verified no-gesture renderer center. Run once per fixture with roles swapped.
The control capture is the same fixture's stationary blank/pre-open image.
Use two post-open PNG captures and no overlay/marker over the sampled region.
"""
import argparse, io, json, math, sqlite3
from pathlib import Path
from PIL import Image

def require(ok, text):
    if not ok:
        raise ValueError(text)

def png(source, size=None, *, tile=False):
    with Image.open(source, formats=("PNG",)) as image:
        require(image.width * image.height <= 16777216, "PNG too large")
        require(size is None or image.size == size, "bad PNG dimensions")
        require(image.mode in ("RGB", "RGBA"), "RGB/RGBA expected")
        if tile:
            return image.convert("RGBA")
        if image.mode == "RGBA":
            require(image.getchannel("A").getextrema() == (255, 255), "alpha must be opaque")
        return image.convert("RGB")

def tile_grid(db, z, center, width, height, *, pixel_center=None):
    lat, lon = center if pixel_center is None else (0,0)
    require(0 <= z <= 19 and -85.05112878 <= lat <= 85.05112878 and -180 <= lon <= 180, "viewport unknown")
    n = 1 << z
    wx = (lon + 180) % 360 / 360 * n * 256
    wy = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) * n * 128
    if pixel_center is not None:
        wx,wy=pixel_center
        require(math.isfinite(wx) and math.isfinite(wy) and 0<=wx<n*256 and 0<=wy<=n*256,"invalid projected center")
    left, top = wx - width / 2, wy - height / 2
    metadata = db.execute("SELECT value FROM metadata WHERE name='scheme'").fetchall()
    require(len(metadata) <= 1, "duplicate scheme")
    scheme = metadata[0][0].lower() if metadata else "tms"
    require(scheme in ("tms", "xyz"), "unknown scheme")
    out = Image.new("RGB", (width, height))
    seen = Image.new("1", out.size)
    for x in range(math.floor(left / 256), math.ceil((left + width) / 256)):
        for y in range(max(0, math.floor(top / 256)), min(n, math.ceil((top + height) / 256))):
            row = y if scheme == "xyz" else n - 1 - y
            matches = db.execute("SELECT CASE WHEN length(tile_data)<=1048576 THEN tile_data END FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=? LIMIT 2", (z, x % n, row)).fetchall()
            require(len(matches) <= 1, "duplicate tile")
            if matches:
                payload = matches[0][0]
                require(isinstance(payload, bytes), "bad tile payload")
                xy = math.floor(x * 256 - left + .5), math.floor(y * 256 - top + .5)
                tile = png(io.BytesIO(payload), (256, 256), tile=True)
                out.paste(tile.convert("RGB"), xy)
                seen.paste(tile.getchannel("A").point([0] * 255 + [255], "1"), xy)
    return out, seen

def compare(expected, wrong, shot_a, shot_b, blank, roads):
    reference, coverage = expected
    other, other_coverage = wrong
    require(len({i.size for i in (reference, coverage, other, other_coverage, shot_a, shot_b, blank)}) == 1, "crop mismatch")
    require(bool(roads), "road palette unknown")
    checked = 0
    distinct = set()
    for y in range(4, reference.height - 4):
        for x in range(4, reference.width - 4):
            q = x, y
            if not coverage.getpixel(q):
                continue
            rgb = reference.getpixel(q)
            if rgb not in roads:
                continue
            require(shot_a.getpixel(q) == shot_b.getpixel(q) == rgb, f"unstable or wrong road pixel {q}")
            checked += 1
            if not other_coverage.getpixel(q) or other.getpixel(q) != rgb:
                distinct.add(q)
    require(checked >= 32 and len(distinct) >= 32, "insufficient fixture-distinct road evidence")
    absent = sum(blank.getpixel(q) != reference.getpixel(q) for q in distinct)
    require(absent >= 32 and absent * 10 >= len(distinct) * 9, "blank matches road signature")
    return {"road_pixels": checked, "fixture_distinct_pixels": len(distinct), "blank_absent_pixels": absent}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--wrong-db", required=True, type=Path)
    p.add_argument("--frames", nargs=2, required=True, type=Path)
    p.add_argument("--blank", required=True, type=Path)
    p.add_argument("--bounds", nargs=4, type=int, required=True)
    p.add_argument("--zoom", type=int, required=True)
    p.add_argument("--center", nargs=2, type=float, required=True, metavar=("LAT", "LON"))
    p.add_argument("--road", action="append", required=True, help="known opaque RGB RRGGBB; repeat if needed")
    a = p.parse_args()
    require(a.db.resolve()!=a.wrong_db.resolve(), "identical fixture paths")
    require(all(len(s)==6 for s in a.road), "invalid palette")
    roads = {tuple(bytes.fromhex(s)) for s in a.road}
    images = [png(path) for path in (*a.frames, a.blank)]
    require(len({i.size for i in images}) == 1, "frame size changed")
    x, y, r, b = a.bounds
    width, height = r-x, b-y
    require(0 <= x < r <= images[0].width and 0 <= y < b <= images[0].height and 12 <= width <= 4096 and 12 <= height <= 4096, "Canvas bounds missing/invalid")
    grids = []
    for path in (a.db,a.wrong_db):
        db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
        try:
            grids.append(tile_grid(db, a.zoom, a.center, width, height))
        finally:
            db.close()
    print(json.dumps(compare(*grids, *(i.crop(tuple(a.bounds)) for i in images), roads), sort_keys=True))

if __name__ == "__main__":
    main()

