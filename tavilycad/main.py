import io
from pathlib import Path

import trimesh
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from . import pipeline
from .checks import analyze_trimesh
from .config import ConfigError, build_volume_mm, key_status, require_env
from .jobs import JobStore
from .llm import TokenFactory
from . import logo, settings as app_settings
from .projects import ProjectStore
from .search import probe_sites, run_search, search_logo_images
from .sites import SITES

app = FastAPI(title="TavilyCAD")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_methods=["*"],
    allow_headers=["*"],
)

projects = ProjectStore()
jobs = JobStore()
llm = TokenFactory()

MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp"}


@app.exception_handler(ConfigError)
async def config_error_handler(_, exc: ConfigError):
    return PlainTextResponse(str(exc), status_code=503)


def _project(pid: str):
    p = projects.get(pid)
    if not p:
        raise HTTPException(404, "Project not found.")
    return p


def _version(pid: str, number: int):
    p = _project(pid)
    for v in p.versions:
        if v.number == number:
            return v
    raise HTTPException(404, "Version not found.")


@app.get("/api/health")
def health():
    cfg = app_settings.load_settings()
    return {
        "keys": key_status(), "build_volume_mm": build_volume_mm(), "units": cfg["units"], "include_other": cfg["include_other"],
        "sites": [{"key": s.key, "label": s.label, "enabled": s.key in cfg["enabled_sites"]} for s in SITES.values()],
    }


class SettingsRequest(BaseModel):
    build_volume_mm: list[float]
    units: str = "mm"
    enabled_sites: list[str] | None = None
    include_other: bool | None = None


@app.get("/api/settings")
def get_settings():
    return app_settings.load_settings()


@app.put("/api/settings")
def put_settings(req: SettingsRequest):
    try:
        return app_settings.save_settings(req.build_volume_mm, req.units, req.enabled_sites, req.include_other)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/models")
def list_models():
    return {"models": llm.list_models()}


class SearchRequest(BaseModel):
    query: str
    sites: list[str] | None = None
    include_other: bool | None = None


@app.post("/api/search")
def search(req: SearchRequest):
    if not req.query.strip():
        raise HTTPException(400, "Query is empty.")
    unknown = [k for k in (req.sites or []) if k not in SITES]
    if unknown:
        raise HTTPException(400, f"Unknown sites: {', '.join(unknown)}")
    require_env("TAVILY_API_KEY")
    cfg = app_settings.load_settings()
    sites = req.sites if req.sites is not None else cfg["enabled_sites"]
    include_other = cfg["include_other"] if req.include_other is None else req.include_other
    if not sites and not include_other:
        raise HTTPException(400, "Turn on at least one site or 'Include other sites'.")
    job = jobs.start("", lambda h: run_search(req.query, sites, include_other, llm=llm, log=h.events, on_partial=h.set_result))
    return {"job_id": job.id}


class SiteTestRequest(BaseModel):
    query: str = "phone stand"


@app.post("/api/sites/test")
def test_sites(req: SiteTestRequest):
    from .search import _client

    client = _client()
    job = jobs.start("", lambda h: {"sites": probe_sites(client, h.events, req.query.strip() or "phone stand")})
    return {"job_id": job.id}


class LogoSearchRequest(BaseModel):
    query: str
    max_results: int = 12


@app.post("/api/logo-images")
def logo_images(req: LogoSearchRequest):
    if not req.query.strip():
        raise HTTPException(400, "Query is empty.")
    if not 1 <= req.max_results <= 24:
        raise HTTPException(422, "max_results must be between 1 and 24.")
    require_env("TAVILY_API_KEY")

    def run(h):
        candidates = search_logo_images(req.query, req.max_results, log=h.events)
        with h.span("local", f"Downloading and checking {len(candidates)} images", "flatness check, no model call") as ev:
            ranked = logo.rank_candidates(candidates)
            ev.detail = f"{len(ranked)} usable · {sum(1 for r in ranked if r['flat'])} flat enough to extrude"
        return {"images": ranked}

    return {"job_id": jobs.start("", run).id}


class LogoProjectRequest(BaseModel):
    url: str = Field(max_length=2048)


@app.post("/api/projects/from-logo")
def create_logo_project(req: LogoProjectRequest):
    try:
        logo.check_url_safe(req.url)
    except logo.UnsafeURL as e:
        raise HTTPException(400, str(e))
    project = projects.create(48, f"Logo from {req.url}", None, "image/png", kind="logo", source_url=req.url)
    job = jobs.start(project.id, lambda h: pipeline.build_logo_project(project, req.url, h), events=project.events)
    return {"project_id": project.id, "job_id": job.id}


@app.post("/api/projects")
async def create_project(
    height_mm: float = Form(...),
    prompt: str = Form(""),
    image: UploadFile | None = File(None),
):
    if height_mm <= 0 or height_mm > 1000:
        raise HTTPException(400, "height_mm must be between 0 and 1000.")
    data, mime = None, "image/png"
    if image is not None:
        mime = image.content_type or ""
        if mime not in IMAGE_TYPES:
            raise HTTPException(400, "Image must be PNG, JPEG or WebP.")
        data = await image.read()
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(400, "Image is larger than 10 MB.")
    if not data and not prompt.strip():
        raise HTTPException(400, "Provide an image, a text prompt, or both.")

    project = projects.create(height_mm, prompt.strip(), data, mime)
    job = jobs.start(project.id, lambda h: pipeline.generate(project, llm, h), events=project.events)
    return {"project_id": project.id, "job_id": job.id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    return job.to_dict()


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    if not jobs.cancel(job_id):
        raise HTTPException(404, "Job not found.")
    return {"ok": True}


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    return _project(pid).state()


class EditRequest(BaseModel):
    instruction: str


@app.post("/api/projects/{pid}/edit")
def edit_project(pid: str, req: EditRequest):
    project = _project(pid)
    if not req.instruction.strip():
        raise HTTPException(400, "Instruction is empty.")
    job = jobs.start(pid, lambda h: pipeline.edit(project, req.instruction.strip(), llm, h), events=project.events)
    return {"job_id": job.id}


class ParamsRequest(BaseModel):
    values: dict[str, float]


@app.post("/api/projects/{pid}/params")
def set_params(pid: str, req: ParamsRequest):
    project = _project(pid)
    try:
        pipeline.set_params(project, req.values)
    except (ValueError, pipeline.BuildFailed) as e:
        raise HTTPException(400, str(e))
    return project.state()


@app.post("/api/projects/{pid}/undo")
def undo(pid: str):
    project = _project(pid)
    if not project.undo():
        raise HTTPException(400, "Nothing to undo.")
    return project.state()


@app.post("/api/projects/{pid}/redo")
def redo(pid: str):
    project = _project(pid)
    if not project.redo():
        raise HTTPException(400, "Nothing to redo.")
    return project.state()


@app.post("/api/projects/{pid}/versions/{number}/restore")
def restore_version(pid: str, number: int):
    project = _project(pid)
    if not project.restore(number):
        raise HTTPException(404, "Version not found.")
    return project.state()


@app.get("/api/projects/{pid}/versions/{number}/model.stl")
def download_stl(pid: str, number: int):
    return FileResponse(_version(pid, number).stl_path, media_type="model/stl", filename=f"tavilycad-{pid}-v{number}.stl")


@app.get("/api/projects/{pid}/versions/{number}/model.step")
def download_step(pid: str, number: int):
    return FileResponse(_version(pid, number).step_path, media_type="application/step", filename=f"tavilycad-{pid}-v{number}.step")


@app.get("/api/projects/{pid}/versions/{number}/script")
def get_script(pid: str, number: int):
    return PlainTextResponse(_version(pid, number).script)


@app.get("/api/projects/{pid}/reference")
def get_reference(pid: str):
    project = _project(pid)
    path = project.directory / "reference"
    if not path.exists():
        raise HTTPException(404, "This project has no reference image.")
    return FileResponse(path, media_type=project.mime)


MAX_ANALYZE_BYTES = 150 * 1024 * 1024
ANALYZE_TYPES = {"stl", "obj", "3mf", "glb", "gltf", "ply"}


@app.post("/api/analyze")
def analyze_upload(file: UploadFile = File(...)):
    """Printability report for a user-supplied mesh file (used by the viewer)."""
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in ANALYZE_TYPES:
        raise HTTPException(400, f"Cannot analyze .{ext} files. Use STL, OBJ, 3MF, GLB or PLY.")
    data = file.file.read(MAX_ANALYZE_BYTES + 1)
    if len(data) > MAX_ANALYZE_BYTES:
        raise HTTPException(400, "File is larger than 150 MB.")
    try:
        mesh = trimesh.load(io.BytesIO(data), file_type=ext, force="mesh")
        if not len(mesh.faces):
            raise ValueError("no faces")
    except Exception:
        raise HTTPException(400, "This file could not be read as a mesh.")
    return analyze_trimesh(mesh).model_dump()


WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
if (WEB_DIST / "index.html").exists():
    # Registered last so API routes win. Unknown non-API paths fall back to the SPA.
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found.")
        target = (WEB_DIST / path).resolve()
        if path and target.is_file() and WEB_DIST.resolve() in target.parents:
            return FileResponse(target)
        return FileResponse(WEB_DIST / "index.html")
