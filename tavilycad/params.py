"""Named-parameter convention for generated scripts.

A parameter is a top-level line like:
    HEIGHT = 40.0  # param min=10 max=120 unit=mm
The UI turns these into sliders; changing one rewrites the number and re-runs the
script without any model call.
"""
import re

from pydantic import BaseModel

LINE = re.compile(
    r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<value>-?\d+(?:\.\d+)?)\s*#\s*param\b(?P<meta>.*)$",
    re.MULTILINE,
)
META = re.compile(r"(\w+)=([^\s]+)")


class Param(BaseModel):
    name: str
    value: float
    min: float
    max: float
    unit: str = "mm"


def extract_params(script: str) -> list[Param]:
    params = []
    for m in LINE.finditer(script):
        meta = dict(META.findall(m["meta"]))
        value = float(m["value"])
        lo = float(meta.get("min", value / 4 if value > 0 else value * 4))
        hi = float(meta.get("max", value * 4 if value > 0 else value / 4))
        params.append(Param(name=m["name"], value=value, min=lo, max=hi, unit=meta.get("unit", "mm")))
    return params


def apply_params(script: str, values: dict[str, float]) -> str:
    known = {p.name: p for p in extract_params(script)}
    for name, value in values.items():
        if name not in known:
            raise ValueError(f"Unknown parameter '{name}'.")
        p = known[name]
        if not (p.min <= value <= p.max):
            raise ValueError(f"{name} must be between {p.min:g} and {p.max:g} {p.unit}.")

    def replace(m: re.Match) -> str:
        if m["name"] not in values:
            return m.group(0)
        number = f"{values[m['name']]:g}"
        return re.sub(r"=\s*-?\d+(?:\.\d+)?", f"= {number}", m.group(0), count=1)

    return LINE.sub(replace, script)
