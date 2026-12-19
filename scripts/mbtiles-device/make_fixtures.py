"""Generate two single-tile, z13-only Android diagnostic MBTiles from public OSM masks."""
import base64, hashlib, io, json, sqlite3, sys
from pathlib import Path
from PIL import Image

source = json.loads(Path(__file__).with_name("road-masks.json").read_text())
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=False)
expected = {"uelen": (232, 6123, 40), "anadyr": (8135, 6045, 647)}
assert {f["name"] for f in source["fixtures"]} == set(expected)
assert len(source["fixtures"]) == len(expected)
for f in source["fixtures"]:
    name = f["name"]
    assert (f["x"], f["tms_y"], f["expected_opaque"]) == expected[name]
    png = base64.b64decode(f["png_base64"], validate=True)
    assert len(png) <= 8192
    assert hashlib.sha256(png).hexdigest() == f["mask_sha256"]
    with Image.open(io.BytesIO(png), formats=("PNG",)) as img:
        assert img.mode == "RGBA" and img.size == (256, 256)
        colors = dict((pixel, n) for n, pixel in img.getcolors(maxcolors=2))
        assert colors == {(42,81,57,255):f["expected_opaque"], (0,0,0,0):65536-f["expected_opaque"]}
    assert f["z"] == 13
    file = out / (name+"-roads-pilot.mbtiles")
    db = sqlite3.connect(file)
    with db:
        db.execute("CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB NOT NULL, PRIMARY KEY (zoom_level,tile_column,tile_row))")
        metadata = {"name": name, "format": "png", "scheme": "tms", "type": "overlay",
                    "minzoom": "13", "maxzoom": "13", "attribution": source["attribution"],
                    "description": source["purpose"], "source": source["source"],
                    "data_license": source["data_license"], "version": "1.1"}
        db.executemany("INSERT INTO metadata VALUES (?,?)", sorted(metadata.items()))
        db.execute("INSERT INTO tiles VALUES (?,?,?,?)", (13,f["x"],f["tms_y"],png))
        assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
    db.close()
    print(name, f["expected_opaque"], hashlib.sha256(file.read_bytes()).hexdigest())
