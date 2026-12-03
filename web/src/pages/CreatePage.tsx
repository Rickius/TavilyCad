import { useEffect, useRef, useState, type DragEvent } from "react";
import { Shell } from "../components/Shell";
import { Banner } from "../components/Banner";
import { ModelWorkspace } from "../components/ModelWorkspace";
import { api } from "../lib/api";
import { useProjectSession } from "../lib/useProjectSession";

const STEPS = ["Describing", "Writing code", "Building", "Refining 1 of 2", "Refining 2 of 2", "Done"];

function stepIndex(stage: string, round: number): number {
  if (stage === "describing") return 0;
  if (stage === "writing" || stage === "editing") return 1;
  if (stage === "building" || stage === "fixing") return 2;
  if (stage === "refining") return 2 + Math.max(1, Math.min(round, 2));
  return 0;
}

export default function CreatePage() {
  const session = useProjectSession("tavilycad.projectId", "image");
  const { projectId, project, running, job, jobKind, problem, lastStage } = session;
  const picker = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [size, setSize] = useState("");
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    if (!file) return;
    const url = URL.createObjectURL(file);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  useEffect(() => { if (project && !size) setSize(String(project.height_mm)); }, [project, size]);

  function chooseFile(f: File | undefined | null) {
    if (!f) return;
    if (!["image/png", "image/jpeg", "image/webp"].includes(f.type)) {
      session.setProblem({ title: "That file is not a supported image.", text: "Use PNG, JPG or WebP." });
      return;
    }
    session.setProblem(null);
    setFile(f);
  }

  const sizeNum = parseFloat(size);
  const sizeOk = Number.isFinite(sizeNum) && sizeNum > 0 && sizeNum <= 1000;

  async function generate() {
    if (!sizeOk) return;
    session.setProblem(null);
    try {
      let image = file;
      if (!image && projectId) {
        const blob = await (await fetch(api.referenceUrl(projectId))).blob();
        image = new File([blob], "reference", { type: blob.type });
      }
      if (!image) return;
      setBusy(true);
      const r = await api.createProject(image, sizeNum);
      session.start(r.project_id, r.job_id, "generate");
    } catch (e) {
      session.setProblem({ title: "Could not start generation.", text: e instanceof Error ? e.message : "" });
    } finally {
      setBusy(false);
    }
  }

  const hasModel = project?.current_version != null;
  const hasInput = !!file || !!projectId;
  const failed = !running && job?.status === "failed" && jobKind === "generate" && !hasModel;
  const showWorkspace = running || hasModel || failed;
  const refineRounds = project?.versions.filter((v) => v.instruction.startsWith("Auto-refine")).length ?? 0;
  const warnings = project?.report?.warnings.length ?? 0;
  const showStepper = jobKind === "generate" && (running || failed || (hasModel && job?.status === "done"));
  const cur = running || failed ? stepIndex(lastStage.stage, lastStage.round) : STEPS.length;
  const shownThumb = previewUrl ?? (projectId && project ? api.referenceUrl(projectId) : null);
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDragging(false); chooseFile(e.dataTransfer.files[0]); };

  return (
    <Shell>
      <input ref={picker} className="file-input" type="file" accept="image/png,image/jpeg,image/webp" aria-label="Choose an image" onChange={(e) => { chooseFile(e.target.files?.[0]); e.target.value = ""; }} />
      <div className="stack" style={{ gap: 6 }}>
        <h1 className="page-title">Create from image</h1>
        <p className="page-intro">Works best for geometric and mechanical objects. Organic shapes, like animals or faces, come out approximate.</p>
      </div>
      {problem ? <Banner title={problem.title} detail={problem.detail}>{problem.text}</Banner> : null}

      {!hasInput ? (
        <section className="row" aria-label="Upload image">
          <div className="bigdrop" style={dragging ? { borderColor: "var(--color-lavender)" } : undefined}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={onDrop}>
            <h2>Drop an image of the object</h2>
            <p>PNG, JPG or WebP. One object, clear background works best.</p>
            <button type="button" className="btn btn--ghost" onClick={() => picker.current?.click()}>Choose an image</button>
          </div>
          <div className="panel col-side--wide" style={{ flex: "0 0 340px" }}>
            <div className="field"><label htmlFor="size" style={{ fontSize: 14, fontWeight: 600, color: "var(--text-primary)" }}>Real-world size</label>
              <div className="input-wrap"><input id="size" type="number" min="0" placeholder="Overall height" value={size} onChange={(e) => setSize(e.target.value)} /><span className="unit">mm</span></div></div>
            <p className="muted" style={{ fontSize: 13 }}>Required. The model is scaled so its overall height matches this.</p>
            <button type="button" className="btn btn--lg" disabled>Generate model</button>
          </div>
        </section>
      ) : (
        <section className="input-strip" aria-label="Input">
          <div className="ref-thumb">{shownThumb ? <img src={shownThumb} alt="Reference" /> : "image"}</div>
          <div className="stack" style={{ flex: "1 1 200px", gap: 4, minWidth: 0 }}>
            <span style={{ fontSize: 15, fontWeight: 600 }}>{file?.name ?? "Reference image"}</span>
            <button type="button" className="linkbtn" style={{ alignSelf: "flex-start" }} onClick={() => picker.current?.click()}>Replace image</button>
          </div>
          <div className="field"><label htmlFor="size2">Real-world size, overall height</label>
            <div className="input-wrap" style={{ height: 44, width: 180 }}>
              <input id="size2" type="number" min="0" value={size} onChange={(e) => setSize(e.target.value)} aria-invalid={size !== "" && !sizeOk} /><span className="unit">mm</span>
            </div></div>
          <button type="button" className="btn btn--primary btn--lg" style={{ alignSelf: "flex-end" }} disabled={!sizeOk || running || busy} onClick={generate}>
            {hasModel || failed ? "Generate again" : "Generate model"}
          </button>
        </section>
      )}

      {showStepper ? (
        <section className="stepper-wrap" aria-label="Progress">
          <ol className="stepper">
            {STEPS.map((label, i) => {
              const state = i < cur ? "is-done" : i === cur ? (failed ? "is-error" : "is-now") : "";
              const mark = state === "is-done" ? "✓ " : state === "is-now" ? "● " : state === "is-error" ? "! " : "";
              return <li key={label} className={state}><span>{mark}{label}</span></li>;
            })}
          </ol>
          <div className="stepper-foot">
            <div role="status">
              {running ? (job?.message || "Starting…") : failed ? `Stopped at ${STEPS[cur] ?? "Building"}.` : `Done. ${refineRounds ? `${refineRounds} refine round${refineRounds === 1 ? "" : "s"} improved the model` : "The refine check found nothing to change"}${warnings ? ", with printability warnings (see the activity log)" : ""}.`}
            </div>
            {running && job ? <button type="button" className="btn btn--ghost btn--sm" onClick={() => api.cancelJob(job.id).catch(() => undefined)}>Cancel</button> : null}
          </div>
        </section>
      ) : null}
      {running && jobKind === "edit" ? (
        <div className="mono muted" role="status" style={{ fontSize: 13 }}>{job?.message || "Applying your change…"} {job ? <button type="button" className="linkbtn" onClick={() => api.cancelJob(job.id).catch(() => undefined)}>Cancel</button> : null}</div>
      ) : null}

      {showWorkspace ? (
        <ModelWorkspace session={session}
          placeholder="No model yet. Fix the error above and generate again."
          editHint="Describe a change, like: add a 5 mm hole in the center" />
      ) : null}
    </Shell>
  );
}
