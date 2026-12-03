from pathlib import Path

import numpy as np
import trimesh
from pydantic import BaseModel

from .config import build_volume_mm


class MeshReport(BaseModel):
    dimensions_mm: tuple[float, float, float]
    triangle_count: int
    is_watertight: bool
    min_wall_thickness_mm: float | None
    fits_build_volume: bool
    warnings: list[str]


def _estimate_min_wall(mesh: trimesh.Trimesh, samples: int = 400) -> float | None:
    """Rough estimate: shoot rays inward from surface samples and take a low percentile of hit distances."""
    try:
        points, face_idx = trimesh.sample.sample_surface(mesh, samples, seed=0)
        normals = mesh.face_normals[face_idx]
        origins = points - normals * 1e-3
        locations, ray_idx, _ = mesh.ray.intersects_location(origins, -normals, multiple_hits=False)
        if len(ray_idx) == 0:
            return None
        dists = np.linalg.norm(locations - origins[ray_idx], axis=1)
        return float(np.percentile(dists, 2))
    except Exception:
        return None


def analyze_mesh(stl_path: Path, min_wall_mm: float = 0.8) -> MeshReport:
    return analyze_trimesh(trimesh.load(stl_path, force="mesh"), min_wall_mm)


def analyze_trimesh(mesh: trimesh.Trimesh, min_wall_mm: float = 0.8) -> MeshReport:
    dims = tuple(float(v) for v in mesh.extents)
    watertight = bool(mesh.is_watertight)
    wall = _estimate_min_wall(mesh) if watertight else None
    bx, by, bz = build_volume_mm()
    fits = all(a <= b for a, b in zip(sorted(dims), sorted((bx, by, bz))))

    warnings = []
    if not watertight:
        warnings.append("Mesh is not watertight; slicers may fail or produce gaps.")
    if wall is not None and wall < min_wall_mm:
        warnings.append(f"Thin walls: estimated minimum thickness {wall:.2f} mm (below {min_wall_mm} mm).")
    if not fits:
        warnings.append(f"Model ({dims[0]:.0f} x {dims[1]:.0f} x {dims[2]:.0f} mm) does not fit the build volume.")

    return MeshReport(
        dimensions_mm=dims,
        triangle_count=int(len(mesh.faces)),
        is_watertight=watertight,
        min_wall_thickness_mm=wall,
        fits_build_volume=fits,
        warnings=warnings,
    )
