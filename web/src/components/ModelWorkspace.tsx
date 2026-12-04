import { useEffect, useMemo, useState, type FormEvent } from "react";
import { ActivityLog } from "./ActivityLog";
import { ViewerCanvas } from "./ViewerCanvas";
import { api, type ProjectState } from "../lib/api";
import { fmtLength, sliderStep, type Units } from "../lib/format";
import { useHealth } from "../lib/health";
import { parseModel, type LoadedModel } from "../lib/loadModel";
import type { ProjectSession } from "../lib/useProjectSession";

const isFlag = (p: { min: number; max: number }) => p.min === 0 && p.max === 1;

/** Activity log, viewer, edit chat and parameters for one project. Shared by Create and Logo. */
export function ModelWorkspace({ session, placeholder, editHint }: { session: ProjectSession; placeholder: string; editHint: string }) {
  const { projectId, project, running, jobKind, events } = session;
  const { health } = useHealth();
  const units: Units = health?.units ?? "mm";
  const [bounds, setBounds] = useState(() => localStorage.getItem("tavilycad.bounds") === "1");
  const toggleBounds = () => setBounds((on) => { localStorage.setItem("tavilycad.bounds", on ? "0" : "1"); return !on; });
  const [instruction, setInstruction] = useState("");
  const [draft, setDraft] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState(false);
  const [model, setModel] = useState<LoadedModel | null>(null);

  const version = project?.current_version ?? null;
  const hasModel = version !== null;

  useEffect(() => { setDraft({}); }, [project]);

  useEffect(() => {
    if (!projectId || version === null) { setModel(null); return; }
    let cancelled = false;
    fetch(api.modelUrl(projectId, version, "stl"))
      .then((r) => { if (!r.ok) throw new Error("model download failed"); return r.arrayBuffer(); })
      .then((buf) => parseModel("model.stl", buf))
      .then((m) => { if (!cancelled) setModel(m); })
      .catch(() => { if (!cancelled) session.setProblem({ title: "Could not load the model preview." }); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, version]);

  async function submitEdit(e: FormEvent) {
    e.preventDefault();
    const text = instruction.trim();
    if (!text || !projectId || running) return;
    session.setProblem(null);
    try {
      const r = await api.edit(projectId, text);
      setInstruction("");
      session.start(projectId, r.job_id, "edit");
    } catch (err) {
      session.setProblem({ title: "Could not send that change.", text: err instanceof Error ? err.message : "" });
    }
  }

  async function commitParam(name: string, value = draft[name]) {
    if (!projectId || value === undefined || busy) return;
    setBusy(true);
    session.setProblem(null);
    try {
      session.setProject(await api.setParams(projectId, { [name]: value }));
    } catch (err) {
      session.setProblem({ title: "That value could not be built.", text: err instanceof Error ? err.message : "" });
      setDraft((d) => { const n = { ...d }; delete n[name]; return n; });
    } finally {
      setBusy(false);
    }
  }

  async function moveInHistory(action: () => Promise<ProjectState>) {
    if (!projectId || busy || running) return;
    setBusy(true);
    session.setProblem(null);
    try {
      session.setProject(await action());
    } catch (err) {
      session.setProblem({ title: "Could not change the version.", text: err instanceof Error ? err.message : "" });
    } finally {
      setBusy(false);
    }
  }

  const messages = useMemo(() => {
    const out: { who: "user" | "app"; text: string; version?: number }[] = [];
    (project?.versions ?? []).forEach((v, i) => {
      if (i === 0) out.push({ who: "app", text: `First build. Saved as v${v.version}.`, version: v.version });
      else if (v.instruction.startsWith("Auto-refine")) out.push({ who: "app", text: `${v.instruction}. Saved as v${v.version}.`, version: v.version });
      else if (v.instruction.startsWith("Set ")) out.push({ who: "app", text: `${v.instruction}. Rebuilt as v${v.version} without a model call.`, version: v.version });
      else { out.push({ who: "user", text: v.instruction }); out.push({ who: "app", text: `Applied. Rebuilt as v${v.version}.`, version: v.version }); }
    });
    return out;
  }, [project]);

  return (
    <div className="workspace">
      <div className="ws-log">
        <ActivityLog events={events} running={running} title={jobKind === "edit" && running ? "Activity · applying your change" : "Activity"} />
      </div>
      <div id="viewer" className="viewer ws-viewer">
        {!model ? <div className="viewer-floor" aria-hidden="true" /> : null}
        <ViewerCanvas object={model && hasModel ? model.object : null} wireframe={false} grid bounds={bounds} units={units} />
        {hasModel && model ? (
          <div className="viewer-controls">
            {bounds ? (
              <span className="viewer-dims" aria-live="polite">
                W {fmtLength(model.dimensionsMm[0], units)} · D {fmtLength(model.dimensionsMm[1], units)} · H {fmtLength(model.dimensionsMm[2], units)}
              </span>
            ) : null}
            <button type="button" className="btn btn--tool" aria-pressed={bounds} onClick={toggleBounds} title="Show a box around the model with its width, depth and height">Bounds</button>
          </div>
        ) : null}
        {hasModel && version !== null ? <span className="viewer-tag">v{version}</span> : null}
        {!hasModel ? <div className="viewer-center muted" style={{ padding: 24, textAlign: "center" }}>{running ? "The model appears here after the first build." : placeholder}</div> : null}
      </div>
      <aside className="ws-side" aria-label="Parameters">
        <div className="aside-card">
          <h2 className="ws-side-title">Parameters</h2>
          <div className="tabpanel">
            {project?.parameters.length ? project.parameters.map((p) => {
              const value = draft[p.name] ?? p.value;
              if (isFlag(p)) {
                return (
                  <div className="switch-row" key={p.name}>
                    <span id={`l-${p.name}`} className="mono" style={{ fontSize: 13 }}>{p.name}</span>
                    <button type="button" className="switch" role="switch" aria-checked={value === 1} aria-labelledby={`l-${p.name}`} disabled={busy || running}
                      onClick={() => { const next = value === 1 ? 0 : 1; setDraft((d) => ({ ...d, [p.name]: next })); void commitParam(p.name, next); }} />
                  </div>
                );
              }
              return (
                <div className={`range-row${busy ? " pending" : ""}`} key={p.name}>
                  <div className="range-head"><label htmlFor={`p-${p.name}`}>{p.name}</label><output htmlFor={`p-${p.name}`}>{value} {p.unit}</output></div>
                  <input id={`p-${p.name}`} type="range" min={p.min} max={p.max} step={sliderStep(p)} value={value} disabled={busy || running}
                    onChange={(e) => setDraft((d) => ({ ...d, [p.name]: parseFloat(e.target.value) }))}
                    onPointerUp={() => commitParam(p.name)} onKeyUp={() => commitParam(p.name)} onBlur={() => commitParam(p.name)} />
                  <div className="range-ends"><span>{p.min}</span><span>{p.max}</span></div>
                </div>
              );
            }) : <p className="muted">Parameters appear after the first build.</p>}
            <p className="muted" style={{ fontSize: 12 }}>Changing a parameter rebuilds the model on your machine without calling an AI model.</p>
          </div>
          {hasModel && projectId && version !== null ? (
            <div className="ws-downloads">
              <a className="btn btn--primary btn--sm" href={api.modelUrl(projectId, version, "stl")} download>Download STL</a>
              <a className="btn btn--outline btn--sm" href={api.modelUrl(projectId, version, "step")} download>Download STEP</a>
            </div>
          ) : null}
        </div>
      </aside>
      <div className="panel ws-edits" style={{ padding: 14, gap: 10 }}>
        <div className="edits-head">
          <h2 className="muted" style={{ fontSize: 13 }}>Edits</h2>
          {hasModel ? (
            <div className="edits-actions">
              <button type="button" className="btn btn--tool" disabled={!project?.can_undo || busy || running} onClick={() => projectId && void moveInHistory(() => api.undo(projectId))} title="Go back to the version this one was built from">Undo</button>
              <button type="button" className="btn btn--tool" disabled={!project?.can_redo || busy || running} onClick={() => projectId && void moveInHistory(() => api.redo(projectId))} title="Return to the version you undid">Redo</button>
            </div>
          ) : null}
        </div>
        <form className="edit-form" onSubmit={submitEdit}>
          <label className="sr-only" htmlFor="edit">Edit instruction</label>
          <div className="input-wrap input-wrap--text">
            <input id="edit" type="text" value={instruction} onChange={(e) => setInstruction(e.target.value)} disabled={!hasModel || running} placeholder={editHint} />
          </div>
          <span className="mic-slot" aria-hidden="true" />
          <button type="submit" className="btn btn--primary btn-icon" aria-label="Send instruction" disabled={!hasModel || running || !instruction.trim()}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg>
          </button>
        </form>
        {hasModel ? <p className="muted" style={{ fontSize: 12 }}>A Token Factory model rewrites the script for each change you type here. Newest messages appear first.</p> : null}
        {messages.length ? (
          <ul className="messages" aria-label="Edit history, newest first">
            {[...messages].reverse().map((m, i) => (
              <li key={i} className={m.who === "user" ? "msg msg--user" : "msg"}>
                <small>{m.who === "user" ? "You" : "TavilyCAD"}</small>
                <span>{m.text}</span>
                {m.version === undefined ? null : m.version === version ? (
                  <small className="msg-current">Current version</small>
                ) : (
                  <button type="button" className="linkbtn msg-restore" disabled={busy || running} onClick={() => projectId && void moveInHistory(() => api.restore(projectId, m.version!))}>Restore v{m.version}</button>
                )}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </div>
  );
}
