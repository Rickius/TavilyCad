import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type ActivityEvent, type Job, type ProjectState } from "./api";
import { useJob } from "./useJob";

export type JobKind = "generate" | "edit";
export interface Problem { title: string; text?: string; detail?: string }

function describeFailure(jobKind: JobKind, projectKind: string, error: string | null): Problem {
  const detail = error ?? undefined;
  if (jobKind === "edit") return { title: "That change could not be built.", text: "The model is unchanged. Try rephrasing the change.", detail };
  if (projectKind === "logo") return { title: "The logo could not be built.", text: "Try another image, or pick a flatter one.", detail };
  const fixes = error?.includes("fix attempts");
  return { title: fixes ? "The script failed after 3 fix attempts." : "Generation failed.", text: "The last error is below. Try a clearer image or generate again.", detail };
}

/** One model project: server state, the running job (with live activity events), and the last failure. */
export function useProjectSession(storageKey: string, projectKind: "image" | "logo") {
  const [projectId, setProjectId] = useState<string | null>(() => localStorage.getItem(storageKey));
  const [project, setProject] = useState<ProjectState | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobKind, setJobKind] = useState<JobKind>("generate");
  const [problem, setProblem] = useState<Problem | null>(null);
  const [lastStage, setLastStage] = useState({ stage: "describing", round: 0 });
  const kindRef = useRef(jobKind);
  kindRef.current = jobKind;

  const refresh = useCallback(async (id: string) => {
    const p = await api.getProject(id);
    setProject(p);
    return p;
  }, []);

  const { job, running, lostContact } = useJob(jobId, (j: Job) => {
    setJobId(null);
    if (j.status === "failed") setProblem(describeFailure(kindRef.current, projectKind, j.error));
    if (j.project_id) void refresh(j.project_id).catch(() => undefined);
  });

  useEffect(() => {
    if (job && !["queued", "done", "failed", "cancelled"].includes(job.stage)) setLastStage({ stage: job.stage, round: job.round });
  }, [job]);

  useEffect(() => {
    if (lostContact) setProblem({ title: "Lost contact with the server.", text: lostContact });
  }, [lostContact]);

  useEffect(() => {
    if (!projectId) { setProject(null); return; }
    refresh(projectId).catch((e) => {
      if (e instanceof ApiError && e.status === 404) { localStorage.removeItem(storageKey); setProjectId(null); }
    });
  }, [projectId, refresh, storageKey]);

  const start = useCallback((id: string, newJobId: string, kind: JobKind = "generate") => {
    localStorage.setItem(storageKey, id);
    setProblem(null);
    setLastStage({ stage: kind === "edit" ? "editing" : "describing", round: 0 });
    setJobKind(kind);
    if (id !== projectId) setProject(null);
    setProjectId(id);
    setJobId(newJobId);
  }, [projectId, storageKey]);

  const reset = useCallback(() => {
    localStorage.removeItem(storageKey);
    setProjectId(null);
    setProject(null);
    setProblem(null);
  }, [storageKey]);

  const events: ActivityEvent[] = running && job ? job.events : project?.events ?? job?.events ?? [];

  return { projectId, project, setProject, job, jobKind, running, jobId, problem, setProblem, lastStage, events, start, reset, refresh };
}

export type ProjectSession = ReturnType<typeof useProjectSession>;
