import { useEffect, useMemo, useRef, useState } from "react";
import type { ActivityEvent, Actor } from "../lib/api";

const LABEL: Record<Actor, string> = { tavily: "Tavily", token_factory: "Token Factory", local: "TavilyCAD" };
const HINT: Record<Actor, string> = {
  tavily: "web search and page extraction", token_factory: "AI model calls", local: "work done on your machine",
};

function clock(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

function took(ms: number | null): string {
  if (ms === null) return "";
  if (ms < 100) return "<0.1 s";
  return ms < 10_000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms / 1000)} s`;
}

export function ActivityLog({ events, running = false, title = "Activity" }: { events: ActivityEvent[]; running?: boolean; title?: string }) {
  const [open, setOpen] = useState(true);
  const list = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const [following, setFollowing] = useState(true);

  const summary = useMemo(() => {
    const by = (a: Actor) => events.filter((e) => e.actor === a);
    const tokens = by("token_factory").reduce((n, e) => n + (e.meta.tokens ?? 0), 0);
    return [
      by("tavily").length ? `Tavily ${by("tavily").length} call${by("tavily").length === 1 ? "" : "s"}` : "",
      by("token_factory").length ? `Token Factory ${by("token_factory").length} call${by("token_factory").length === 1 ? "" : "s"}${tokens ? ` · ${tokens.toLocaleString("en-US")} tokens` : ""}` : "",
      by("local").length ? `TavilyCAD ${by("local").length} step${by("local").length === 1 ? "" : "s"}` : "",
    ].filter(Boolean).join("  ·  ");
  }, [events]);

  useEffect(() => {
    const el = list.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [events, open]);

  function jumpToLatest() {
    const el = list.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    pinned.current = true;
    setFollowing(true);
  }

  return (
    <section className="activity" aria-label={title}>
      <div className="activity-head">
        <button type="button" className="activity-toggle" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
          <span aria-hidden="true">{open ? "▾" : "▸"}</span> {title}
          {running ? <span className="activity-live" role="status"> · working</span> : null}
        </button>
        <span className="activity-summary" title={summary}>{summary || "Nothing yet"}</span>
      </div>
      {open ? (
        <>
          <div className="activity-body">
          <div className="activity-list" ref={list} role="log" aria-live="polite" aria-label="Activity events"
            onScroll={(e) => { const el = e.currentTarget; const at = el.scrollHeight - el.scrollTop - el.clientHeight < 24; pinned.current = at; setFollowing(at); }}>
            {events.length === 0 ? <p className="activity-empty">{running ? "Starting…" : "Activity appears here while Tavily, Token Factory and TavilyCAD work."}</p> : null}
            {events.map((e) => (
              <div key={e.id} className={`activity-row activity-row--${e.status}`}>
                <span className="activity-time">{clock(e.ts)}</span>
                <span className={`actor actor--${e.actor}`} title={HINT[e.actor]}>{LABEL[e.actor]}</span>
                <span className="activity-main">
                  <span className="activity-action">{e.action}</span>
                  {e.detail ? <span className="activity-detail">{e.detail}</span> : null}
                  {e.actor === "tavily" && e.meta.query ? (
                    <span className="activity-query" title="The exact query sent to Tavily">
                      <b>query</b> “{e.meta.query}”
                    </span>
                  ) : null}
                  {e.actor === "tavily" && e.meta.params ? <span className="activity-detail activity-meta">{e.meta.params}</span> : null}
                  {e.actor === "token_factory" && (e.meta.model || e.meta.tokens) ? (
                    <span className="activity-detail activity-meta">
                      {[e.meta.model, e.meta.tokens ? `${e.meta.tokens.toLocaleString("en-US")} tokens` : ""].filter(Boolean).join(" · ")}
                    </span>
                  ) : null}
                </span>
                <span className="activity-status" aria-label={e.status}>
                  {e.status === "running" ? <span className="activity-dot" aria-hidden="true" /> : e.status === "error" ? "!" : e.status === "cancelled" ? "–" : "✓"}
                  {" "}{took(e.duration_ms)}
                </span>
              </div>
            ))}
          </div>
          {!following ? <button type="button" className="btn btn--tool activity-jump" onClick={jumpToLatest}>Jump to latest ↓</button> : null}
          </div>
          <div className="activity-legend" aria-hidden="true">
            {(Object.keys(LABEL) as Actor[]).map((a) => <span key={a}><i className={`actor actor--${a}`}>{LABEL[a]}</i> {HINT[a]}</span>)}
          </div>
        </>
      ) : null}
    </section>
  );
}
