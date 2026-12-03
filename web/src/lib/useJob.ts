import { useEffect, useRef, useState } from "react";
import { api, type Job } from "./api";

const TERMINAL = ["done", "failed", "cancelled"];

/** Poll a job once a second until it finishes. Partial results and live events appear while it runs. */
export function useJob<R = unknown>(jobId: string | null, onFinish?: (job: Job<R>) => void) {
  const [job, setJob] = useState<Job<R> | null>(null);
  const [lostContact, setLostContact] = useState<string | null>(null);
  const finish = useRef(onFinish);
  finish.current = onFinish;

  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    setJob(null);
    setLostContact(null);
    const tick = async () => {
      try {
        const j = await api.getJob<R>(jobId);
        if (stopped) return;
        setJob(j);
        if (TERMINAL.includes(j.status)) { finish.current?.(j); return; }
      } catch (e) {
        if (!stopped) setLostContact(e instanceof Error ? e.message : "Lost contact with the server.");
        return;
      }
      timer = setTimeout(tick, 700);
    };
    timer = setTimeout(tick, 0);
    return () => { stopped = true; clearTimeout(timer); };
  }, [jobId]);

  const running = jobId !== null && !lostContact && (job === null || !TERMINAL.includes(job.status));
  return { job, running, lostContact };
}
