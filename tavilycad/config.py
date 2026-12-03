import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

TOKEN_FACTORY_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
DATA_DIR = Path(os.environ.get("TAVILYCAD_DATA_DIR", Path.home() / ".tavilycad"))


class ConfigError(RuntimeError):
    pass


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value


def env_build_volume_mm() -> tuple[float, float, float]:
    raw = os.environ.get("BUILD_VOLUME_MM", "220,220,250")
    x, y, z = (float(v) for v in raw.split(","))
    return x, y, z


def build_volume_mm() -> tuple[float, float, float]:
    """Saved UI settings win over the .env default."""
    from .settings import load_settings

    x, y, z = load_settings()["build_volume_mm"]
    return float(x), float(y), float(z)


def key_status() -> dict[str, bool]:
    return {
        "TAVILY_API_KEY": bool(os.environ.get("TAVILY_API_KEY", "").strip()),
        "NEBIUS_API_KEY": bool(os.environ.get("NEBIUS_API_KEY", "").strip()),
        "NEBIUS_VISION_MODEL": bool(os.environ.get("NEBIUS_VISION_MODEL", "").strip()),
        "NEBIUS_CODE_MODEL": bool(os.environ.get("NEBIUS_CODE_MODEL", "").strip()),
    }
