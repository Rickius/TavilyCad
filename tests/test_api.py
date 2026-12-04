import re
import time

import pytest
from fastapi.testclient import TestClient

from tavilycad import main
from tavilycad.projects import ProjectStore

SCRIPT = '''import cadquery as cq
WIDTH = 40.0  # param min=10 max=100 unit=mm
result = cq.Workplane("XY").box(WIDTH, 20, 10)
'''
BROKEN = 'import cadquery as cq\nresult = cq.Workplane("XY").box(1,1,1).faces(">Q")\n'


class FakeLLM:
    def __init__(self, first_script=SCRIPT, good_enough=True):
        self.first_script = first_script
        self.good_enough = good_enough
        self.fix_calls = 0

    def describe(self, prompt, height_mm, image=None, mime="image/png"):
        return {"object": "block", "shapes": ["box"]}

    def write_script(self, description, height_mm):
        return self.first_script

    def fix_script(self, script, error, extra=""):
        self.fix_calls += 1
        return SCRIPT

    def critique(self, reference, mime, renders, description, script, dims_mm=None):
        assert dims_mm and len(dims_mm) == 3
        assert len(renders) == 5
        return {"good_enough": self.good_enough, "differences": ["too short"]}

    def revise_from_critique(self, script, differences, extra=""):
        return re.sub(r"20, \d+\)", "20, 15)", script)

    def edit_script(self, script, instruction, extra=""):
        return re.sub(r"20, \d+\)", "20, 30)", script)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "projects", ProjectStore(tmp_path))
    return TestClient(main.app)


def wait(client, job_id, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.3)
    raise AssertionError("job did not finish")


def create(client, **fields):
    data = {"height_mm": "10", "prompt": "a block", **fields}
    return client.post("/api/projects", data=data, files={"image": ("a.png", b"\x89PNG fake", "image/png")})


def test_full_flow_generate_edit_params_undo(client, monkeypatch):
    llm = FakeLLM(first_script=BROKEN, good_enough=False)
    monkeypatch.setattr(main, "llm", llm)

    r = create(client)
    assert r.status_code == 200, r.text
    pid, job_id = r.json()["project_id"], r.json()["job_id"]
    job = wait(client, job_id)
    assert job["status"] == "done", job

    state = client.get(f"/api/projects/{pid}").json()
    assert llm.fix_calls == 1  # broken first script fixed once
    assert [v["version"] for v in state["versions"]] == [1, 2, 3]  # initial + two auto-refine rounds
    assert state["report"]["is_watertight"] and state["parameters"][0]["name"] == "WIDTH"

    stl = client.get(f"/api/projects/{pid}/versions/3/model.stl")
    assert stl.status_code == 200 and len(stl.content) > 100
    assert client.get(f"/api/projects/{pid}/versions/3/model.step").status_code == 200

    edit = client.post(f"/api/projects/{pid}/edit", json={"instruction": "make it deeper"}).json()
    assert wait(client, edit["job_id"])["status"] == "done"
    state = client.get(f"/api/projects/{pid}").json()
    assert state["current_version"] == 4 and "20, 30)" in state["script"]

    state = client.post(f"/api/projects/{pid}/params", json={"values": {"WIDTH": 60}}).json()
    assert state["current_version"] == 5 and "WIDTH = 60" in state["script"]
    assert client.post(f"/api/projects/{pid}/params", json={"values": {"WIDTH": 999}}).status_code == 400

    state = client.post(f"/api/projects/{pid}/undo").json()
    assert state["current_version"] == 4 and state["can_redo"]
    state = client.post(f"/api/projects/{pid}/redo").json()
    assert state["current_version"] == 5

    client.post(f"/api/projects/{pid}/undo")
    client.post(f"/api/projects/{pid}/undo")
    state = client.post(f"/api/projects/{pid}/params", json={"values": {"WIDTH": 30}}).json()
    assert state["current_version"] == 6 and not state["can_redo"]  # a new edit clears redo...
    assert [v["version"] for v in state["versions"]] == [1, 2, 3, 4, 5, 6]  # ...but keeps every version
    assert state["versions"][5]["parent"] == 3 and state["versions"][3]["parent"] == 3


def test_restore_and_undo_walk_the_version_tree(client, monkeypatch):
    monkeypatch.setattr(main, "llm", FakeLLM(good_enough=True))
    r = create(client).json()
    pid = r["project_id"]
    assert wait(client, r["job_id"])["status"] == "done"
    state = client.get(f"/api/projects/{pid}").json()
    assert state["current_version"] == 1 and not state["can_undo"] and not state["can_redo"]

    for width in (30, 50, 60):
        state = client.post(f"/api/projects/{pid}/params", json={"values": {"WIDTH": width}}).json()
    assert state["current_version"] == 4 and state["can_undo"]

    state = client.post(f"/api/projects/{pid}/versions/2/restore").json()
    assert state["current_version"] == 2 and "WIDTH = 30" in state["script"]
    assert state["can_undo"] and not state["can_redo"]  # restore is a jump, not an undo step

    state = client.post(f"/api/projects/{pid}/params", json={"values": {"WIDTH": 55}}).json()
    assert state["current_version"] == 5 and state["versions"][4]["parent"] == 2
    assert [v["version"] for v in state["versions"]] == [1, 2, 3, 4, 5]  # v3 and v4 are still there

    state = client.post(f"/api/projects/{pid}/undo").json()  # back to the version v5 was built from
    assert state["current_version"] == 2 and state["can_redo"]
    state = client.post(f"/api/projects/{pid}/redo").json()
    assert state["current_version"] == 5 and not state["can_redo"]

    assert client.get(f"/api/projects/{pid}/versions/3/model.stl").status_code == 200
    state = client.post(f"/api/projects/{pid}/versions/1/restore").json()
    assert state["current_version"] == 1 and not state["can_undo"]
    assert client.post(f"/api/projects/{pid}/undo").status_code == 400
    assert client.post(f"/api/projects/{pid}/redo").status_code == 400
    assert client.post(f"/api/projects/{pid}/versions/99/restore").status_code == 404
    assert client.post(f"/api/projects/{pid}/versions/1/restore").json()["current_version"] == 1  # idempotent


def test_generation_fails_after_three_fix_attempts(client, monkeypatch):
    llm = FakeLLM(first_script=BROKEN)
    llm.fix_script = lambda script, error, extra="": BROKEN
    monkeypatch.setattr(main, "llm", llm)
    job = wait(client, create(client).json()["job_id"])
    assert job["status"] == "failed" and "3 fix attempts" in job["error"]


def test_input_validation(client):
    assert client.post("/api/projects", data={"height_mm": "10"}).status_code == 400
    assert create(client, height_mm="0").status_code == 400
    bad = client.post("/api/projects", data={"height_mm": "10"}, files={"image": ("a.gif", b"x", "image/gif")})
    assert bad.status_code == 400
    assert client.get("/api/projects/nope").status_code == 404
    assert client.post("/api/search", json={"query": "  "}).status_code == 400


def test_missing_keys_give_clear_error(client, monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    r = client.post("/api/search", json={"query": "ornament"})
    assert r.status_code == 503 and "TAVILY_API_KEY" in r.text
    assert client.get("/api/health").json()["keys"]["TAVILY_API_KEY"] is False


def test_settings_roundtrip_and_validation(client, tmp_path, monkeypatch):
    from tavilycad import settings

    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    assert client.get("/api/settings").json()["units"] == "mm"
    r = client.put("/api/settings", json={"build_volume_mm": [256, 256, 300], "units": "in"})
    assert r.status_code == 200 and r.json()["build_volume_mm"] == [256, 256, 300]
    assert client.get("/api/health").json()["build_volume_mm"] == [256, 256, 300]
    assert client.put("/api/settings", json={"build_volume_mm": [256, 0, 300]}).status_code == 400
    assert client.put("/api/settings", json={"build_volume_mm": [1, 1, 1], "units": "ft"}).status_code == 400


def test_analyze_upload(client, tmp_path):
    from tavilycad.sandbox import run_script

    r = run_script(SCRIPT, tmp_path)
    ok = client.post("/api/analyze", files={"file": ("block.stl", r.stl_path.read_bytes(), "model/stl")})
    assert ok.status_code == 200
    assert ok.json()["is_watertight"] and ok.json()["triangle_count"] > 0
    assert client.post("/api/analyze", files={"file": ("x.dwg", b"1", "application/octet-stream")}).status_code == 400
    assert client.post("/api/analyze", files={"file": ("bad.stl", b"not a mesh", "model/stl")}).status_code == 400


def test_reference_image_served(client, monkeypatch):
    monkeypatch.setattr(main, "llm", FakeLLM())
    pid = create(client).json()["project_id"]
    r = client.get(f"/api/projects/{pid}/reference")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_search_runs_as_a_job_with_live_events(client, monkeypatch):
    from tests.test_search import FakeLLM as SearchLLM, FakeTavily
    from tavilycad import search as search_mod

    monkeypatch.setenv("TAVILY_API_KEY", "test")
    monkeypatch.setattr(search_mod, "_client", lambda: FakeTavily())
    monkeypatch.setattr(main, "llm", SearchLLM())
    r = client.post("/api/search", json={"query": "ornament", "sites": ["grabcad", "printables"], "include_other": True})
    assert r.status_code == 200
    job = wait(client, r.json()["job_id"])
    assert job["status"] == "done", job["error"]
    res = job["result"]
    assert {x["source_site"] for x in res["results"]} == {"grabcad", "printables"}
    assert res["other"] and res["site_status"]["grabcad"]["count"] == 1
    assert {e["actor"] for e in job["events"]} == {"tavily", "token_factory", "local"}


def test_search_uses_saved_site_settings(client, monkeypatch, tmp_path):
    from tests.test_search import FakeLLM as SearchLLM, FakeTavily
    from tavilycad import search as search_mod, settings

    fake = FakeTavily()
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setenv("TAVILY_API_KEY", "test")
    monkeypatch.setattr(search_mod, "_client", lambda: fake)
    monkeypatch.setattr(main, "llm", SearchLLM())
    saved = client.put("/api/settings", json={"build_volume_mm": [220, 220, 250], "enabled_sites": ["printables"], "include_other": False})
    assert saved.status_code == 200 and saved.json()["enabled_sites"] == ["printables"]
    health = client.get("/api/health").json()
    assert [s["key"] for s in health["sites"] if s["enabled"]] == ["printables"] and health["include_other"] is False
    job = wait(client, client.post("/api/search", json={"query": "ornament"}).json()["job_id"])
    assert job["status"] == "done"
    assert fake.calls[0]["include_domains"] == ["printables.com"] and all("exclude_domains" not in c for c in fake.calls)
    bad = client.put("/api/settings", json={"build_volume_mm": [1, 1, 1], "enabled_sites": [], "include_other": False})
    assert bad.status_code == 400
    assert client.put("/api/settings", json={"build_volume_mm": [1, 1, 1], "enabled_sites": ["nope"]}).status_code == 400
    assert client.post("/api/search", json={"query": "x", "sites": ["nope"]}).status_code == 400


def test_site_test_job_returns_per_site_counts(client, monkeypatch):
    from tests.test_search import FakeTavily
    from tavilycad import search as search_mod

    monkeypatch.setenv("TAVILY_API_KEY", "test")
    monkeypatch.setattr(search_mod, "_client", lambda: FakeTavily())
    job = wait(client, client.post("/api/sites/test", json={"query": "stand"}).json()["job_id"])
    sites = job["result"]["sites"]
    assert sites["grabcad"]["count"] == 1 and sites["cults3d"]["count"] == 0 and len(sites) == 8
    assert len(job["events"]) == 8


def test_project_events_tag_who_did_what(client, monkeypatch):
    class TF(FakeLLM):
        vision_model, code_model = "vision-x", "code-x"

        def __init__(self):
            super().__init__(first_script=BROKEN, good_enough=False)

        def pop_usage(self):
            return {"total": 100}

    monkeypatch.setattr(main, "llm", TF())
    made = create(client).json()
    assert wait(client, made["job_id"])["status"] == "done"
    state = client.get(f"/api/projects/{made['project_id']}").json()
    events = state["events"]
    tf = [e for e in events if e["actor"] == "token_factory"]
    local = [e for e in events if e["actor"] == "local"]
    assert {e["meta"]["model"] for e in tf} == {"vision-x", "code-x"} and all(e["meta"]["tokens"] == 100 for e in tf)
    assert any(e["action"] == "Describing the image" for e in tf) and any(e["action"].startswith("Fixing the script") for e in tf)
    assert any(e["action"] == "Building the model" and e["status"] == "error" for e in local)  # the broken first script
    assert any(e["action"] == "Checking printability" for e in local) and any(e["action"] == "Rendering 5 views of the model" for e in local)
    assert all(e["duration_ms"] is not None for e in events)
    assert state["kind"] == "image"


def test_printability_warnings_appear_in_the_activity_log(client, monkeypatch):
    thin = 'import cadquery as cq\nWIDTH = 40.0  # param min=10 max=100 unit=mm\nresult = cq.Workplane("XY").box(WIDTH, 20, 0.4)\n'
    monkeypatch.setattr(main, "llm", FakeLLM(first_script=thin))
    made = create(client).json()
    assert wait(client, made["job_id"])["status"] == "done"
    state = client.get(f"/api/projects/{made['project_id']}").json()
    check = next(e for e in state["events"] if e["action"] == "Checking printability")
    assert "⚠ Thin walls" in check["detail"] and "watertight" in check["detail"]
