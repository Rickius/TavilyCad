import { useEffect, useRef, useState, type DragEvent } from "react";
import { Shell } from "../components/Shell";
import { Banner } from "../components/Banner";
import { Checks } from "../components/Checks";
import { ActivityLog } from "../components/ActivityLog";
import { useClientEvents } from "../lib/clientEvents";
import { ViewerCanvas, type ViewerHandle } from "../components/ViewerCanvas";
import { api, type MeshReport } from "../lib/api";
import { CorruptFileError, SUPPORTED, UnsupportedFileError, parseModel, toStl, type LoadedModel } from "../lib/loadModel";
import { fmtInt, fmtLength, type Units } from "../lib/format";
import { useHealth } from "../lib/health";
import { useHandoff } from "../lib/handoff";

const ANALYZABLE = ["stl", "obj", "3mf", "glb", "gltf"];
const LARGE = 1_000_000;

type Status = "empty" | "loading" | "loaded" | "unsupported" | "corrupt";

export default function ViewerPage() {
  const { health } = useHealth();
  const handoff = useHandoff();
  const canvas = useRef<ViewerHandle>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [status, setStatus] = useState<Status>("empty");
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");
  const [model, setModel] = useState<LoadedModel | null>(null);
  const [report, setReport] = useState<MeshReport | null>(null);
  const [reportNote, setReportNote] = useState<string | undefined>();
  const [drag, setDrag] = useState(false);
  const [wireframe, setWireframe] = useState(false);
  const [grid, setGrid] = useState(true);
  const [units, setUnits] = useState<Units>("mm");
  const [largeDismissed, setLargeDismissed] = useState(false);
  const activity = useClientEvents();

  useEffect(() => { if (health) setUnits(health.units); }, [health]);

  async function load(fileName: string, data: ArrayBuffer, file?: Blob) {
    setName(fileName);
    setStatus("loading");
    setReport(null);
    setReportNote(undefined);
    setLargeDismissed(false);
    const readId = activity.start(`Reading ${fileName}`, `${(data.byteLength / 1024).toFixed(0)} KB, parsed in your browser`);
    try {
      const m = await parseModel(fileName, data);
      activity.finish(readId, `${fmtInt(m.triangles)} triangles`);
      setModel(m);
      setStatus("loaded");
      void analyze(fileName, m, file ?? new Blob([data]));
    } catch (e) {
      activity.finish(readId, e instanceof Error ? e.message : "could not be read", "error");
      setModel(null);
      if (e instanceof UnsupportedFileError) { setStatus("unsupported"); setMessage(e.message); }
      else { setStatus("corrupt"); setMessage(e instanceof CorruptFileError || e instanceof Error ? e.message : ""); }
    }
  }

  async function analyze(fileName: string, m: LoadedModel, file: Blob) {
    setReportNote("Analyzing…");
    const checkId = activity.start("Checking printability", "analysed by your local TavilyCAD server; the file is not sent anywhere else");
    try {
      let blob: Blob = file;
      let nameForServer = fileName;
      if (!ANALYZABLE.includes(m.ext)) {
        if (m.triangles > 500_000) { setReportNote("Too large to check automatically."); activity.finish(checkId, "skipped: too many triangles for an automatic check"); return; }
        blob = new Blob([await toStl(m)]);
        nameForServer = "model.stl";
      }
      const rep = await api.analyze(blob, nameForServer);
      setReport(rep);
      activity.finish(checkId, `${rep.is_watertight ? "watertight" : "not watertight"}${rep.warnings.length ? ` · ${rep.warnings.length} warning(s)` : ""}`);
    } catch (e) {
      activity.finish(checkId, e instanceof Error ? e.message : "unavailable", "error");
      setReportNote(e instanceof Error ? `Checks unavailable: ${e.message}` : "Checks unavailable.");
    }
  }

  async function openFile(file: File | undefined | null) {
    if (!file) return;
    await load(file.name, await file.arrayBuffer(), file);
  }

  useEffect(() => {
    const pending = handoff.current;
    if (pending) { handoff.current = null; void load(pending.name, pending.buffer); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); void openFile(e.dataTransfer.files[0]); };
  const showModel = status === "loaded" && model;
  const dims = model?.dimensionsMm;
  const buildVolume = health?.build_volume_mm ?? [220, 220, 250];
  const isLarge = !!model && model.triangles > LARGE;

  return (
    <Shell>
      <input ref={picker} className="file-input" type="file" accept={SUPPORTED.map((e) => "." + e).join(",")} aria-label="Choose a model file" onChange={(e) => { void openFile(e.target.files?.[0]); e.target.value = ""; }} />
      <div className="stack" style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
        <h1 className="page-title">Viewer</h1>
        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <span className="mono muted" style={{ fontSize: 13 }}>STL, OBJ, 3MF, GLB, STEP</span>
          <button type="button" className="btn btn--primary" onClick={() => picker.current?.click()}>Open file</button>
        </div>
      </div>
      {status === "unsupported" ? (
        <Banner title="This file type is not supported." action={<button type="button" className="btn btn--ghost btn--sm" onClick={() => picker.current?.click()}>Choose another file</button>}>
          {name} cannot be opened. Use STL, OBJ, 3MF, GLB or STEP.
        </Banner>
      ) : null}
      {status === "corrupt" ? (
        <Banner title="This file could not be read." action={<button type="button" className="btn btn--ghost btn--sm" onClick={() => picker.current?.click()}>Choose another file</button>}>
          {name} looks damaged or incomplete. Try exporting it again from your CAD tool.{message ? ` (${message})` : ""}
        </Banner>
      ) : null}
      {isLarge && !largeDismissed ? (
        <Banner kind="info" title="Large model." action={<button type="button" className="btn btn--ghost btn--sm" onClick={() => setLargeDismissed(true)}>Dismiss</button>}>
          {fmtInt(model!.triangles)} triangles. Orbiting may feel slow on this machine.
        </Banner>
      ) : null}
      <div className="row" style={{ flex: 1, alignItems: "stretch" }}>
        <section className="col-main" aria-label="3D viewer">
          <div className="toolbar" role="toolbar" aria-label="Viewer tools">
            <button type="button" className="btn btn--tool" onClick={() => { setWireframe(false); setGrid(true); canvas.current?.resetView(); }}>Reset view</button>
            <button type="button" className="btn btn--tool" aria-pressed={wireframe} onClick={() => setWireframe((v) => !v)}>Wireframe</button>
            <button type="button" className="btn btn--tool" aria-pressed={grid} onClick={() => setGrid((v) => !v)}>Grid</button>
            <span className="spacer" />
            <div className="seg" role="group" aria-label="Units">
              <button type="button" aria-pressed={units === "mm"} onClick={() => setUnits("mm")}>mm</button>
              <button type="button" aria-pressed={units === "in"} onClick={() => setUnits("in")}>in</button>
            </div>
          </div>
          <div id="viewer" className={`viewer viewer--tall${drag ? " is-dragover" : ""}`}
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}>
            {!showModel ? <div className="viewer-floor" aria-hidden="true" /> : null}
            <ViewerCanvas ref={canvas} object={showModel ? model!.object : null} wireframe={wireframe} grid={grid} />
            {showModel ? <div className="viewer-hint">Drag to orbit · scroll to zoom · right-drag to pan</div> : null}
            {status === "empty" && !drag ? (
              <div className="dropzone"><h2>Drop a model here</h2><p>STL, OBJ, 3MF, GLB or STEP. The file stays on your machine.</p>
                <button type="button" className="btn btn--ghost" onClick={() => picker.current?.click()}>Choose a file</button></div>
            ) : null}
            {drag ? <div className="dropzone dropzone--drag"><h2>Release to open</h2><p>Drop the file to load it.</p></div> : null}
            {(status === "unsupported" || status === "corrupt") && !drag ? (
              <div className="dropzone dropzone--error"><h2>Drop a different file</h2><p>STL, OBJ, 3MF, GLB or STEP.</p>
                <button type="button" className="btn btn--ghost" onClick={() => picker.current?.click()}>Choose a file</button></div>
            ) : null}
            {status === "loading" ? (
              <div className="overlay" role="status"><div className="progress"><i className="skel indeterminate" /></div><div className="mono muted" style={{ fontSize: 13 }}>Parsing {name}…</div></div>
            ) : null}
          </div>
        </section>
        <aside className="col-side" aria-label="Model info">
          <div className="panel">
            <div className="stack" style={{ gap: 4 }}>
              <span className="label-sm">File</span>
              <span className="filename">{name || "No file loaded"}</span>
            </div>
            {showModel && dims ? (
              <dl className="facts">
                <dt>Width (x)</dt><dd>{fmtLength(dims[0], units)}</dd>
                <dt>Depth (y)</dt><dd>{fmtLength(dims[1], units)}</dd>
                <dt>Height (z)</dt><dd>{fmtLength(dims[2], units)}</dd>
                <dt>Triangles</dt><dd>{fmtInt(model!.triangles)}</dd>
              </dl>
            ) : <p className="muted">Dimensions and triangle count appear once a model is loaded.</p>}
          </div>
          {showModel ? (
            <div className="panel"><h2>Printability checks</h2><Checks report={report} buildVolume={buildVolume} pending={reportNote} /></div>
          ) : null}
        </aside>
      </div>
      {activity.events.length ? <ActivityLog events={activity.events} title="Activity · this viewer only uses local work" /> : null}
    </Shell>
  );
}
