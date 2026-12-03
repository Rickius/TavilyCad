"""Image/text/logo to CadQuery pipeline. Every step records an activity event saying who did it."""
import io
from contextlib import contextmanager

from PIL import Image

from .checks import analyze_mesh
from .events import EventLog
from .jobs import JobHandle
from .llm import TokenFactory
from .logo import NoShape, fetch_image_bytes, prepare, trace_svg
from .logo_project import SCRIPT as LOGO_SCRIPT, shape_from_svg
from .params import apply_params
from .projects import Project, Version
from .render import render_views
from .sandbox import run_script
from .sites import label_for_host

FIX_ATTEMPTS = 3
REFINE_ROUNDS = 2


class BuildFailed(RuntimeError):
    pass


@contextmanager
def tf_span(log: EventLog, llm, action: str, kind: str, detail: str = ""):
    """A Token Factory call: records the model, duration and token usage."""
    model = getattr(llm, "vision_model" if kind == "vision" else "code_model", "")
    with log.span("token_factory", action, detail, model=model) as ev:
        yield ev
        usage = llm.pop_usage() if hasattr(llm, "pop_usage") else None
        if usage:
            ev.meta["tokens"] = usage["total"]


def _last_line(text: str | None) -> str:
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()]
    return lines[-1][:240] if lines else "unknown error"


def _dims(report: dict) -> str:
    x, y, z = report["dimensions_mm"]
    return f"{x:.0f} × {y:.0f} × {z:.0f} mm"


def _build(project: Project, script: str, out_dir, label: str = "Building the model"):
    ev = project.events.start("local", label, "running the CadQuery script")
    result = run_script(script, out_dir, data=project.data)
    ev.detail = "built" if result.ok else _last_line(result.error)
    project.events.finish(ev, "done" if result.ok else "error")
    return result


def build_with_fixes(script: str, project: Project, llm: TokenFactory, job: JobHandle | None, fixes: int = FIX_ATTEMPTS):
    """Run `script`, asking the code model to fix runtime errors. Returns (script, RunResult, out_dir, number)."""
    number, out_dir = project.next_dir()
    result = _build(project, script, out_dir)
    attempt = 0
    while not result.ok and attempt < fixes:
        attempt += 1
        if job:
            job.update("fixing", f"Script failed; asking the model to fix it (attempt {attempt} of {fixes}).")
        with tf_span(project.events, llm, f"Fixing the script (attempt {attempt} of {fixes})", "code", _last_line(result.error)) as ev:
            script = llm.fix_script(script, result.error or "unknown error", extra=project.data_note)
            ev.detail = "wrote a corrected script"
        result = _build(project, script, out_dir, "Rebuilding the model")
    if not result.ok:
        raise BuildFailed(f"The script still failed after {fixes} fix attempts.\n\n{result.error}")
    return script, result, out_dir, number


def _commit(project: Project, script: str, instruction: str, result) -> Version:
    with project.events.span("local", "Checking printability", "watertight, wall thickness, build volume") as ev:
        report = analyze_mesh(result.stl_path).model_dump()
        bits = [_dims(report), "watertight" if report["is_watertight"] else "not watertight"]
        bits.extend(f"⚠ {w}" for w in report["warnings"])
        ev.detail = " · ".join(bits)
    return project.add_version(script, instruction, result.stl_path, result.step_path, report)


def generate(project: Project, llm: TokenFactory, job: JobHandle) -> None:
    log = project.events
    job.update("describing", "Looking at the reference.")
    with tf_span(log, llm, "Describing the image", "vision", f"overall height {project.height_mm:g} mm") as ev:
        project.description = llm.describe(project.prompt, project.height_mm, project.reference, project.mime)
        ev.detail = f"{project.description.get('object', 'object')} · {'organic' if project.description.get('organic') else 'geometric'}"

    job.update("writing", "Writing the CadQuery script.")
    with tf_span(log, llm, "Writing the CadQuery script", "code") as ev:
        script = llm.write_script(project.description, project.height_mm)
        ev.detail = f"{len(script.splitlines())} lines"

    job.update("building", "Building the model.")
    script, result, _, _ = build_with_fixes(script, project, llm, job)
    _commit(project, script, "Initial model", result)

    for rnd in range(1, REFINE_ROUNDS + 1):
        job.update("refining", f"Comparing the render with the reference (round {rnd} of {REFINE_ROUNDS}).", rnd, REFINE_ROUNDS)
        cur = project.current_version
        with log.span("local", "Rendering 5 views of the model", "for the comparison") as ev:
            views = render_views(cur.stl_path)
            ev.detail = f"{len(views)} images"
        with tf_span(log, llm, f"Comparing renders with your image (round {rnd} of {REFINE_ROUNDS})", "vision") as ev:
            critique = llm.critique(project.reference, project.mime, views, project.description, cur.script, tuple(cur.report["dimensions_mm"]))
            differences = critique.get("differences") or []
            good = bool(critique.get("good_enough")) or not differences
            ev.detail = "matches well enough" if good else f"{len(differences)} difference(s): {differences[0][:120]}"
        if good:
            break
        try:
            with tf_span(log, llm, f"Revising the script (round {rnd})", "code") as ev:
                revised = llm.revise_from_critique(cur.script, differences, extra=project.data_note)
                ev.detail = "applied the differences"
            script, result, _, _ = build_with_fixes(revised, project, llm, job)
        except BuildFailed:
            break  # keep the last good version
        _commit(project, script, f"Auto-refine round {rnd}: {differences[0]}", result)


def edit(project: Project, instruction: str, llm: TokenFactory, job: JobHandle) -> None:
    cur = project.current_version
    if cur is None:
        raise BuildFailed("There is no model to edit yet.")
    job.update("editing", "Applying your change.")
    with tf_span(project.events, llm, "Applying your change", "code", instruction[:200]) as ev:
        revised = llm.edit_script(cur.script, instruction, extra=project.data_note)
        ev.detail = f"“{instruction[:120]}”"
    job.update("building", "Building the model.")
    script, result, _, _ = build_with_fixes(revised, project, llm, job)
    _commit(project, script, instruction, result)


def set_params(project: Project, values: dict[str, float]) -> Version:
    """Change named parameters and rebuild without any model call."""
    cur = project.current_version
    if cur is None:
        raise BuildFailed("There is no model yet.")
    script = apply_params(cur.script, values)
    label = ", ".join(f"{k} = {v:g}" for k, v in values.items())
    _, out_dir = project.next_dir()
    ev = project.events.start("local", f"Rebuilding with {label}", "no model call")
    result = run_script(script, out_dir, data=project.data)
    ev.detail = "built" if result.ok else _last_line(result.error)
    project.events.finish(ev, "done" if result.ok else "error")
    if not result.ok:
        raise BuildFailed(result.error or "Build failed.")
    return _commit(project, script, f"Set {label}", result)


def build_logo_project(project: Project, url: str, job: JobHandle) -> None:
    """Fetch a logo image, trace it, and build the first version from the deterministic logo script."""
    log = project.events
    job.update("fetching", "Downloading the image.")
    with log.span("local", "Downloading the image", label_for_host(url)) as ev:
        data = fetch_image_bytes(url)
        ev.detail = f"{label_for_host(url)} · {len(data) // 1024} KB"

    job.update("tracing", "Tracing the logo outline.")
    with log.span("local", "Tracing the outline", "threshold + potrace") as ev:
        prepared = prepare(data)
        try:
            normal = shape_from_svg(trace_svg(prepared))
        except (NoShape, ValueError) as e:
            raise BuildFailed(str(e)) from e
        try:
            inverted = shape_from_svg(trace_svg(prepared, invert=True))
        except (NoShape, ValueError):
            inverted = normal
        ev.detail = f"{len(normal['items'])} outlines, {sum(len(i['pts']) for i in normal['items'])} points"
    project.data = {"normal": normal, "inverted": inverted}
    project.reference = data
    project.mime = Image.MIME.get(Image.open(io.BytesIO(data)).format or "", "image/png")
    (project.directory / "reference").write_bytes(data)

    job.update("building", "Building the model.")
    number, out_dir = project.next_dir()
    result = _build(project, LOGO_SCRIPT, out_dir)
    if not result.ok:
        raise BuildFailed(result.error or "Build failed.")
    _commit(project, LOGO_SCRIPT, "Traced from image", result)
