"""Turn a traced logo into an editable CadQuery project: a deterministic script plus injected shape data."""
import re

import numpy as np

SCRIPT = '''import cadquery as cq

WIDTH = 48.0  # param min=10 max=150 unit=mm
DEPTH = 3.0  # param min=0.4 max=12 unit=mm
BASE_THICKNESS = 1.2  # param min=0 max=6 unit=mm
BASE_MARGIN = 2.0  # param min=0 max=15 unit=mm
INVERT = 0  # param min=0 max=1 unit=flag

shape = DATA["inverted"] if INVERT else DATA["normal"]

logo = None
for item in shape["items"]:
    pts = [(x * WIDTH, y * WIDTH) for x, y in item["pts"]]
    prism = cq.Workplane("XY").polyline(pts).close().extrude(DEPTH)
    if logo is None:
        logo = prism
    elif item["op"] == "add":
        logo = logo.union(prism)
    else:
        logo = logo.cut(prism)

result = logo.translate((0, 0, BASE_THICKNESS))
if BASE_THICKNESS > 0:
    plate = (
        cq.Workplane("XY")
        .rect(shape["w"] * WIDTH + 2 * BASE_MARGIN, shape["h"] * WIDTH + 2 * BASE_MARGIN)
        .extrude(BASE_THICKNESS + 0.01)
    )
    result = plate.union(result)
'''

DATA_NOTE = """

A variable DATA is injected by the host. Never define, reassign or print it. DATA["normal"] and DATA["inverted"] each hold
{"items": [{"pts": [[x, y], ...], "op": "add" | "cut"}, ...], "w": float, "h": float}: the traced outline of a logo as polygons
centred on the origin, scaled so the longest side is 1.0, ordered outermost first ("cut" items are holes). The script multiplies
points by WIDTH (millimetres). Keep the existing logo-building code unless the change requires editing it, and add new features
(holes, rounded corners, text-free shapes) with ordinary CadQuery operations on `result`."""

_TOKENS = re.compile(r"([MLCZ])([^MLCZ]*)")
_NUMS = re.compile(r"-?\d+(?:\.\d+)?")


def flatten_path(d: str, steps: int = 6) -> list[list[tuple[float, float]]]:
    """Convert the M/L/C/Z path produced by the tracer into polygons (curves sampled into line segments)."""
    polys: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    for cmd, args in _TOKENS.findall(d):
        n = [float(v) for v in _NUMS.findall(args)]
        if cmd == "M":
            cur = [(n[0], n[1])]
        elif cmd == "L":
            for i in range(0, len(n) - 1, 2):
                cur.append((n[i], n[i + 1]))
        elif cmd == "C":
            for i in range(0, len(n) - 5, 6):
                p0 = np.array(cur[-1])
                p1, p2, p3 = (np.array(n[i + j : i + j + 2]) for j in (0, 2, 4))
                for t in np.linspace(0, 1, steps + 1)[1:]:
                    q = (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t**2 * p2 + t**3 * p3
                    cur.append((float(q[0]), float(q[1])))
        elif cmd == "Z":
            if len(cur) > 2:
                if cur[0] == cur[-1]:
                    cur.pop()
                polys.append(cur)
            cur = []
    return polys


def _contains(poly: np.ndarray, point: np.ndarray) -> bool:
    x, y = point
    xs, ys = poly[:, 0], poly[:, 1]
    xj, yj = np.roll(xs, 1), np.roll(ys, 1)
    crosses = ((ys > y) != (yj > y)) & (x < (xj - xs) * (y - ys) / (yj - ys + 1e-12) + xs)
    return bool(crosses.sum() % 2)


def shape_from_svg(svg: str) -> dict:
    """Polygons normalised to a unit longest side, centred, y up, each tagged add (solid) or cut (hole)."""
    d = re.search(r' d="([^"]+)"', svg)
    polys = flatten_path(d.group(1)) if d else []
    if not polys:
        raise ValueError("The traced image has no outlines.")
    arrays = [np.array(p) for p in polys]
    allpts = np.concatenate(arrays)
    lo, hi = allpts.min(axis=0), allpts.max(axis=0)
    side = float(max(hi - lo)) or 1.0
    centre = (lo + hi) / 2

    depths = [sum(1 for j, other in enumerate(arrays) if j != i and _contains(other, a[0])) for i, a in enumerate(arrays)]
    items = []
    for i in sorted(range(len(arrays)), key=lambda k: depths[k]):
        pts = [[round(float((x - centre[0]) / side), 5), round(float((centre[1] - y) / side), 5)] for x, y in arrays[i]]
        items.append({"pts": pts, "op": "add" if depths[i] % 2 == 0 else "cut"})
    return {"items": items, "w": round(float((hi - lo)[0] / side), 5), "h": round(float((hi - lo)[1] / side), 5)}
