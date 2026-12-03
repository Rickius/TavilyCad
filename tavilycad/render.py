"""Headless multi-view renders of a mesh for the vision model.

A small numpy z-buffer rasterizer: no OpenGL, no display, and none of the depth-sorting
artifacts that painter's-algorithm renderers produce on closed meshes.
"""
import io

import numpy as np
import trimesh
from PIL import Image

# (elevation, azimuth) in degrees; camera looks at the model's centre.
VIEWS = {"iso_a": (28, 40), "iso_b": (28, 220), "front": (0, -90), "side": (0, 0), "top": (90, -90)}
BASE_RGB = np.array([0.30, 0.52, 0.85])


def _camera(elev: float, azim: float):
    el, az = np.radians(elev), np.radians(azim)
    toward = np.array([np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)])
    right = np.array([-np.sin(az), np.cos(az), 0.0])
    up = np.array([-np.sin(el) * np.cos(az), -np.sin(el) * np.sin(az), np.cos(el)])
    return toward, right, up


def _render(mesh: trimesh.Trimesh, elev: float, azim: float, size: int) -> bytes:
    toward, right, up = _camera(elev, azim)
    center = mesh.bounds.mean(axis=0)
    v = mesh.vertices - center
    sx, sy, depth = v @ right, v @ up, v @ toward

    span = max(sx.max() - sx.min(), sy.max() - sy.min()) or 1.0
    scale = size * 0.86 / span
    px = (sx - (sx.max() + sx.min()) / 2) * scale + size / 2
    py = size / 2 - (sy - (sy.max() + sy.min()) / 2) * scale

    tris = mesh.faces
    normals = mesh.face_normals.copy()
    normals[normals @ toward < 0] *= -1  # two-sided shading
    light = np.array([0.35, -0.45, 0.82])
    light /= np.linalg.norm(light)
    shade = 0.30 + 0.70 * np.clip(normals @ (0.6 * light + 0.4 * toward), 0, 1)

    zbuf = np.full((size, size), -np.inf)
    img = np.ones((size, size, 3))
    face_shade = np.zeros((size, size))
    covered = np.zeros((size, size), dtype=bool)

    for f, tri in enumerate(tris):
        x, y, z = px[tri], py[tri], depth[tri]
        x0, x1 = int(max(np.floor(x.min()), 0)), int(min(np.ceil(x.max()), size - 1))
        y0, y1 = int(max(np.floor(y.min()), 0)), int(min(np.ceil(y.max()), size - 1))
        if x1 < x0 or y1 < y0:
            continue
        den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        w0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
        w1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
        w2 = 1 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not inside.any():
            continue
        zz = w0 * z[0] + w1 * z[1] + w2 * z[2]
        sl = (slice(y0, y1 + 1), slice(x0, x1 + 1))
        win = inside & (zz > zbuf[sl])
        if not win.any():
            continue
        zbuf[sl][win] = zz[win]
        face_shade[sl][win] = shade[f]
        covered[sl][win] = True

    img[covered] = face_shade[covered][:, None] * BASE_RGB

    # Darken silhouette and crease edges so shapes read clearly.
    edge = np.zeros_like(covered)
    for dy, dx in ((0, 1), (1, 0)):
        a, b = covered[: size - dy, : size - dx], covered[dy:, dx:]
        sa, sb = face_shade[: size - dy, : size - dx], face_shade[dy:, dx:]
        diff = (a != b) | (a & b & (np.abs(sa - sb) > 0.07))
        edge[: size - dy, : size - dx] |= diff
        edge[dy:, dx:] |= diff
    img[edge & covered] *= 0.45

    buf = io.BytesIO()
    Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8)).save(buf, format="PNG")
    return buf.getvalue()


def render_views(stl_path, size_px: int = 400) -> list[bytes]:
    mesh = trimesh.load(stl_path, force="mesh")
    return [_render(mesh, elev, azim, size_px) for elev, azim in VIEWS.values()]
