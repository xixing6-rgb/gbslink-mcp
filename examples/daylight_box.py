"""Write a synthetic classroom with one window, two canopies and 80 indoor sensors. No vendor geometry."""

import json
from pathlib import Path


def create():
    def mesh():
        return {"vertices": [], "triangles": []}

    def quad(geom, material, *corners):
        n = len(geom["vertices"])
        geom["vertices"].extend([list(x) for x in corners])
        geom["triangles"].extend([[material, n, n + 1, n + 2], [material, n, n + 2, n + 3]])

    def horizontal(geom, z, x0, x1, y0, y1, m):
        quad(geom, m, (x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z))

    base = mesh()
    horizontal(base, -0.01, -60, 60, -60, 60, 3)
    horizontal(base, 0, -3, 3, 0, 5, 0)
    horizontal(base, 3.6, -3, 3, 0, 5, 1)
    for x in (-3, 3):
        quad(base, 0, (x, 0, 0), (x, 5, 0), (x, 5, 3.6), (x, 0, 3.6))

    def wall(y, x0, x1, z0, z1, m=0):
        quad(base, m, (x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1))

    wall(5, -3, 3, 0, 3.6)
    wall(0, -3, -1.8, 0, 3.6)
    wall(0, 1.8, 3, 0, 3.6)
    wall(0, -1.8, 1.8, 0, 0.9)
    wall(0, -1.8, 1.8, 2.8, 3.6)
    wall(0, -1.8, 1.8, 0.9, 2.8, 2)
    variants = []
    for name, depth in [("无挑檐", 0), ("短檐", 1), ("长檐", 2)]:
        geom = mesh()
        if depth:
            horizontal(geom, 2.9, -2.5, 2.5, -depth, 0, 1)
        variants.append({"name": name, "mesh": geom})
    return {
        "schema": "GBSLink.daylight/1",
        "units": "m",
        "materials": [["diffuse", 0.48], ["diffuse", 0.75], ["glass", 0.65], ["diffuse", 0.2]],
        "base": base,
        "variants": variants,
        "zones": [
            {
                "name": "课堂",
                "spacing_m": 0.5,
                "points": [[x * 0.5 - 2.25, y * 0.5 + 0.75, 0.8] for y in range(8) for x in range(10)],
            }
        ],
        "outdoor": [
            {
                "name": "檐前",
                "points": [[x * 0.5 - 2.25, -0.25 - y * 0.5, 1.1] for y in range(6) for x in range(10)],
            }
        ],
    }


if __name__ == "__main__":
    dest = Path(__file__).resolve().parent.parent / "models" / "room.json"
    dest.parent.mkdir(exist_ok=True)
    if dest.parent.resolve() != dest.parent:
        raise ValueError("models 不是项目下的普通目录")
    raw = json.dumps(create(), ensure_ascii=False, separators=(",", ":")).encode("utf8")
    if not dest.exists():
        with dest.open("xb") as f:
            f.write(raw)
    elif dest.resolve() != dest or dest.stat().st_size != len(raw) or dest.read_bytes() != raw:
        raise FileExistsError("room.json 已存在，保留现有文件")
    print(dest)
