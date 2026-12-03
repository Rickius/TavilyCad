import pytest

from tavilycad.sandbox import ScriptRejected, run_script, validate_script

GOOD = '''
import cadquery as cq
WIDTH = 40.0  # param min=10 max=100 unit=mm
result = cq.Workplane("XY").box(WIDTH, 20, 10).faces(">Z").workplane().hole(5)
'''


def test_good_script_builds(tmp_path):
    r = run_script(GOOD, tmp_path)
    assert r.ok, r.error
    assert r.stl_path.exists() and r.step_path.exists()


@pytest.mark.parametrize(
    "bad",
    [
        "import os\nresult=None",
        "import subprocess",
        "from os import path",
        "open('/etc/passwd').read()",
        "exec('1')",
        "x = ().__class__.__bases__",
        "import cadquery as cq\ncq.os.system('id')",
        "import cadquery as cq\ncq.importers.importStep('x.step')",
        "import cadquery as cq\ncq.exporters.export(cq.Workplane().box(1,1,1), 'x.stl')",
        "def f(:",
    ],
)
def test_rejects_unsafe_scripts(bad):
    with pytest.raises(ScriptRejected):
        validate_script(bad)


def test_missing_result_reports_error(tmp_path):
    r = run_script("import cadquery as cq\nx = cq.Workplane('XY').box(1,1,1)", tmp_path)
    assert not r.ok and "result" in r.error


def test_runtime_error_returns_traceback(tmp_path):
    r = run_script("import cadquery as cq\nresult = cq.Workplane('XY').box(1,1,1).faces('>Q')", tmp_path)
    assert not r.ok and r.error


def test_infinite_loop_times_out(tmp_path):
    r = run_script("while True:\n    pass\nresult = None", tmp_path, timeout_s=3)
    assert not r.ok and "timed out" in r.error
