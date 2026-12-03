import { useCallback, useRef, useState } from "react";
import type { ActivityEvent } from "./api";

/** Activity events for work the browser does itself (shown as TavilyCAD, "local"). */
export function useClientEvents() {
  const [events, setEvents] = useState<ActivityEvent[]>([]);
  const next = useRef(1);
  const started = useRef(new Map<number, number>());

  const start = useCallback((action: string, detail = "") => {
    const id = next.current++;
    started.current.set(id, performance.now());
    setEvents((e) => [...e, { id, ts: Date.now() / 1000, actor: "local", action, detail, status: "running", duration_ms: null, meta: {} }]);
    return id;
  }, []);

  const finish = useCallback((id: number, detail?: string, status: ActivityEvent["status"] = "done") => {
    const ms = Math.round(performance.now() - (started.current.get(id) ?? performance.now()));
    setEvents((all) => all.map((e) => (e.id === id ? { ...e, status, duration_ms: ms, detail: detail ?? e.detail } : e)));
  }, []);

  const clear = useCallback(() => setEvents([]), []);
  return { events, start, finish, clear };
}
