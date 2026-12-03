import pytest

from tavilycad.checks import analyze_mesh
from tavilycad.params import apply_params, extract_params
from tavilycad.render import render_views
from tavilycad.sandbox import run_script

SCRIPT = '''import cadquery as cq
WIDTH = 40.0  # param min=10 max=100 unit=mm
HEIGHT = 10  # param min=5 max=50
result = cq.Workplane("XY").box(WIDTH, 20, HEIGHT)
'''


def test_extract_params():
    ps = extract_params(SCRIPT)
    assert [(p.name, p.value, p.min, p.max) for p in ps] == [("WIDTH", 40.0, 10, 100), ("HEIGHT", 10.0, 5, 50)]


def test_apply_params_rewrites_value_only():
    out = apply_params(SCRIPT, {"WIDTH": 60})
    assert "WIDTH = 60  # param min=10 max=100 unit=mm" in out
    assert "HEIGHT = 10" in out


def test_apply_params_validates():
    with pytest.raises(ValueError):
        apply_params(SCRIPT, {"WIDTH": 500})
    with pytest.raises(ValueError):
        apply_params(SCRIPT, {"NOPE": 1})


def test_mesh_report_and_renders(tmp_path):
    r = run_script(SCRIPT, tmp_path)
    assert r.ok, r.error
    rep = analyze_mesh(r.stl_path)
    assert rep.is_watertight and rep.fits_build_volume
    assert sorted(round(d) for d in rep.dimensions_mm) == [10, 20, 40]
    views = render_views(r.stl_path)
    assert len(views) == 5 and all(v[:4] == b"\x89PNG" for v in views)


def test_wall_thickness_is_measured(tmp_path):
    r = run_script(SCRIPT, tmp_path)  # 40 x 20 x 10 block
    rep = analyze_mesh(r.stl_path)
    assert rep.min_wall_thickness_mm is not None
    assert 9 < rep.min_wall_thickness_mm < 21  # thinnest direction of a 40x20x10 box is 10 mm


def test_thin_wall_is_flagged(tmp_path):
    thin = """import cadquery as cq
result = cq.Workplane("XY").box(40, 20, 0.4)
"""
    r = run_script(thin, tmp_path)
    rep = analyze_mesh(r.stl_path)
    assert rep.min_wall_thickness_mm is not None and rep.min_wall_thickness_mm < 0.8
    assert any("Thin walls" in w for w in rep.warnings)
