import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Shell } from "../components/Shell";
import { Banner } from "../components/Banner";
import { ActivityLog } from "../components/ActivityLog";
import { api, ApiError, type SearchOutput, type SearchResult } from "../lib/api";
import { useHealth } from "../lib/health";
import { hostOf } from "../lib/format";
import { useJob } from "../lib/useJob";

const OTHER = "__other__";

function Card({ r }: { r: SearchResult }) {
  return (
    <a className="card" href={r.url} target="_blank" rel="noopener noreferrer">
      <div className="card-thumb">{r.thumbnail_url ? <img src={r.thumbnail_url} alt="" loading="lazy" referrerPolicy="no-referrer" /> : "no preview"}</div>
      <div className="card-body">
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <span className="badge">{r.source_label}</span>
          {r.page_type === "collection" ? <span className="tag tag--collection" title="A page listing many models">Collection</span> : null}
        </div>
        <div className="card-title">{r.title}</div>
        <div className="card-snippet">{r.snippet}</div>
        <div className="card-host">
          <span>Opens on {r.source_label} · {hostOf(r.url)}</span>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M7 17L17 7M8 7h9v9" /></svg>
        </div>
      </div>
    </a>
  );
}

export default function SearchPage() {
  const { health } = useHealth();
  const [query, setQuery] = useState("");
  const [searched, setSearched] = useState("");
  const [emptyQuery, setEmptyQuery] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [site, setSite] = useState("all");
  const [includeOther, setIncludeOther] = useState<boolean | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [serverNoKey, setServerNoKey] = useState(false);
  const [starting, setStarting] = useState(false);

  const { job, running, lostContact } = useJob<SearchOutput>(jobId);
  const out = starting ? null : job?.result ?? null;
  const failed = job?.status === "failed" ? job.error : null;

  const enabledSites = (health?.sites ?? []).filter((s) => s.enabled);
  const other = includeOther ?? health?.include_other ?? true;
  const keyMissing = serverNoKey || (health !== null && !health.keys.TAVILY_API_KEY);

  async function run(e?: FormEvent) {
    e?.preventDefault();
    const q = query.trim();
    if (!q) { setEmptyQuery(true); return; }
    setEmptyQuery(false);
    setStartError(null);
    setSearched(q);
    setStarting(true);
    try {
      const r = await api.search(q, other);
      setSite("all");
      setJobId(r.job_id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 503) setServerNoKey(true);
      else setStartError(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setStarting(false);
    }
  }

  const siteResults = out ? (site === "all" ? out.results : site === OTHER ? [] : out.results.filter((r) => r.source_label === site)) : [];
  const otherResults = out ? (site === "all" || site === OTHER ? out.other : []) : [];
  const total = siteResults.length + otherResults.length;
  const nothing = out !== null && !running && out.results.length + out.other.length === 0;
  const waiting = starting || (jobId !== null && out === null && running);

  return (
    <Shell search>
      <div className="hero"><h1>What are we printing?</h1><p>One search across {enabledSites.length || 8} model sites{other ? " and the open web" : ""}.</p></div>
      {keyMissing ? (
        <Banner title="Tavily API key is missing." action={<Link className="btn btn--ghost btn--sm" to="/settings">Open settings</Link>}>
          Add TAVILY_API_KEY to your .env file and restart the app. Search is turned off until then.
        </Banner>
      ) : null}
      {startError || failed || lostContact ? (
        <Banner title="Search failed." action={<button type="button" className="btn btn--ghost btn--sm" onClick={() => run()}>Retry</button>}>{startError ?? failed ?? lostContact}</Banner>
      ) : null}
      <form className="searchbar" role="search" onSubmit={run}>
        <span className="prompt" aria-hidden="true">&gt;</span>
        <label className="sr-only" htmlFor="q">Search models</label>
        <input id="q" type="search" value={query} onChange={(e) => setQuery(e.target.value)} autoComplete="off" disabled={keyMissing} placeholder="christmas ornament" />
        <button type="submit" className="btn btn--primary" disabled={keyMissing || running || starting}>Search</button>
      </form>
      {emptyQuery ? <div className="field-error" role="alert" style={{ color: "var(--color-pink)" }}>Enter a search term to find models.</div> : null}
      <label className="check-row">
        <input type="checkbox" checked={other} onChange={(e) => setIncludeOther(e.target.checked)} />
        Include other sites (open web, checked by a Token Factory model)
      </label>
      <div className="chips" role="group" aria-label="Filter by site">
        <button type="button" className="chip" aria-pressed={site === "all"} onClick={() => setSite("all")}>All sites</button>
        {enabledSites.map((s) => {
          const st = out?.site_status[s.key];
          return (
            <button key={s.key} type="button" className={`chip${st && st.count === 0 ? " chip--empty" : ""}`} aria-pressed={site === s.label} onClick={() => setSite(s.label)}
              title={st && st.count === 0 ? `${s.label} returned no model pages for this search` : undefined}>
              {s.label}{st ? <small>{st.count}</small> : null}
            </button>
          );
        })}
        {out && out.other.length ? <button type="button" className="chip" aria-pressed={site === OTHER} onClick={() => setSite(OTHER)}>Other sites<small>{out.other.length}</small></button> : null}
      </div>

      {jobId || starting ? (
        <>
          <div className="meta-row">
            <span>{waiting ? `Searching for “${searched}”…` : `${total} result${total === 1 ? "" : "s"} · “${searched}”${running ? " · fetching previews" : ""}`}</span>
            <span>sorted by relevance</span>
          </div>
          <ActivityLog events={starting ? [] : job?.events ?? []} running={running || starting} title="What Tavily and Token Factory are doing" />
        </>
      ) : null}

      {waiting ? (
        <div role="status" aria-label="Loading results" className="stack" style={{ gap: 16, paddingTop: 8 }}>
          <div className="grid-cards">
            {Array.from({ length: 6 }, (_, i) => (
              <div key={i} className="card-skel skel">
                <div className="card-thumb" style={{ background: "var(--surface-hatch-b)" }} />
                <div className="card-body" style={{ gap: 10, paddingTop: 4 }}>
                  <div className="bar" style={{ width: 72, height: 18 }} /><div className="bar" style={{ width: "70%", height: 16 }} />
                  <div className="bar" style={{ width: "95%", height: 12 }} /><div className="bar" style={{ width: "60%", height: 12 }} />
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}
      {siteResults.length ? <div className="grid-cards">{siteResults.map((r) => <Card key={r.url} r={r} />)}</div> : null}
      {otherResults.length ? (
        <>
          <h2 className="section-title">Other sites <small>Found on the open web. A Token Factory model kept pages that look like model downloads or collections.</small></h2>
          <div className="grid-cards">{otherResults.map((r) => <Card key={r.url} r={r} />)}</div>
        </>
      ) : null}
      {out && !running && total === 0 && !nothing ? (
        <div className="empty-box"><h2>No {site === OTHER ? "other-site" : site} results</h2><p>Nothing from this source for “{searched}”.</p>
          <button type="button" className="btn btn--ghost" style={{ marginTop: 12 }} onClick={() => setSite("all")}>Clear filters</button></div>
      ) : null}
      {nothing ? <div className="empty-box"><h2>No models found for “{searched}”</h2><p>Try fewer or broader words. The activity log above shows what each source returned.</p></div> : null}
      {!jobId && !starting ? <div className="empty-box"><h2>Search for something to print</h2><p>Type what you need above. Results from GrabCAD, Thingiverse, Printables and more appear here, and you can watch what Tavily and Token Factory are doing.</p></div> : null}
    </Shell>
  );
}
