import json

from .config import DATA_DIR, env_build_volume_mm
from .sites import SITES

SETTINGS_FILE = DATA_DIR / "settings.json"
DEFAULTS = {"build_volume_mm": None, "units": "mm", "enabled_sites": None, "include_other": True}


def load_settings() -> dict:
    data = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            data.update(json.loads(SETTINGS_FILE.read_text()))
        except (OSError, ValueError):
            pass
    if not data.get("build_volume_mm"):
        data["build_volume_mm"] = list(env_build_volume_mm())
    if data.get("enabled_sites") is None:
        data["enabled_sites"] = list(SITES)
    else:
        data["enabled_sites"] = [k for k in data["enabled_sites"] if k in SITES]
    return data


def save_settings(build_volume_mm: list[float], units: str, enabled_sites: list[str] | None = None, include_other: bool | None = None) -> dict:
    if len(build_volume_mm) != 3 or any(v <= 0 for v in build_volume_mm):
        raise ValueError("Build volume X, Y and Z must each be greater than 0.")
    if units not in ("mm", "in"):
        raise ValueError("Units must be 'mm' or 'in'.")
    current = load_settings()
    sites = current["enabled_sites"] if enabled_sites is None else enabled_sites
    unknown = [k for k in sites if k not in SITES]
    if unknown:
        raise ValueError(f"Unknown sites: {', '.join(unknown)}")
    other = current["include_other"] if include_other is None else include_other
    if not sites and not other:
        raise ValueError("Keep at least one site on, or leave 'Include other sites' on.")
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps({"build_volume_mm": build_volume_mm, "units": units, "enabled_sites": sites, "include_other": other}))
    return load_settings()
