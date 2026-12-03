import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Shell } from "../components/Shell";
import { Banner } from "../components/Banner";
import { ActivityLog } from "../components/ActivityLog";
import { ModelWorkspace } from "../components/ModelWorkspace";
import { api, ApiError, type LogoImage } from "../lib/api";
import { useHealth } from "../lib/health";
import { useJob } from "../lib/useJob";
import { useProjectSession } from "../lib/useProjectSession";

function imageName(url: string): string {
  try {
    const last = new URL(url).pathname.split("/").filter(Boolean).pop() ?? url;
    return decodeURIComponent(last);
  } catch {
    return url;
  }
}

export default function LogoPage() {
  const { health } = useHealth();
  const session = useProjectSession("tavilycad.logoProjectId", "logo");
  const [query, setQuery] = useState("");
  const [searched, setSearched] = useState("");
  const [searchJobId, setSearchJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [noKey, setNoKey] = useState(false);
  const [selected, setSelected] = useState<LogoImage | null>(null);

  const search = useJob<{ images: LogoImage[] }>(searchJobId);
  const images = search.job?.result?.images ?? null;
  const searching = search.running;
  const keyMissing = noKey || (health !== null && !health.keys.TAVILY_API_KEY);

  async function runSearch(e: FormEvent) {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;
    setError(null);
    setSelected(null);
    try {
      const r = await api.logoImages(q);
      setSearched(q);
      setSearchJobId(r.job_id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 503) setNoKey(true);
      else setError(err instanceof Error ? err.message : "Search failed.");
    }
  }

  async function pick(img: LogoImage) {
    setSelected(img);
    if (!img.flat) return;
    setError(null);
    try {
      const r = await api.createLogoProject(img.url);
      session.start(r.project_id, r.job_id, "generate");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start building the logo.");
    }
  }

  const hasModel = session.project?.current_version != null;
  const searchFailed = search.job?.status === "failed" ? search.job.error : null;
  const showWorkspace = session.running || hasModel || (session.problem !== null && session.projectId !== null);
  const notFlat = selected !== null && !selected.flat;
  const none = images !== null && images.length === 0 && !searching;

  return (
    <Shell>
      <div className="stack" style={{ gap: 6 }}>
        <h1 className="page-title">Logo to 3D</h1>
        <p className="page-intro">Find a logo image, then extrude it into a printable plate. Works for flat, single-color logos. Once it is built, describe changes in the edit box and a Token Factory model will make them.</p>
      </div>
      {keyMissing ? (
        <Banner title="Tavily API key is missing." action={<Link className="btn btn--ghost btn--sm" to="/settings">Open settings</Link>}>Add TAVILY_API_KEY to your .env file and restart the app.</Banner>
      ) : null}
      {error || searchFailed || search.lostContact ? <Banner title="Something went wrong.">{error ?? searchFailed ?? search.lostContact}</Banner> : null}
      {session.problem ? <Banner title={session.problem.title} detail={session.problem.detail}>{session.problem.text}</Banner> : null}
      <form className="searchbar" role="search" onSubmit={runSearch}>
        <span className="prompt" aria-hidden="true">&gt;</span>
        <label className="sr-only" htmlFor="q">Search for a logo</label>
        <input id="q" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search for a logo, like: Tavily logo" disabled={keyMissing} />
        <button type="submit" className="btn btn--primary" disabled={keyMissing || searching || !query.trim()}>Find logos</button>
      </form>
      {searchJobId ? <ActivityLog events={search.job?.events ?? []} running={searching} title="Activity · logo search" /> : null}
      {notFlat ? (
        <Banner title="This image is not flat enough to extrude." action={<Link className="btn btn--outline btn--sm" to="/create">Open Create from image</Link>}>
          It has shading or fine detail that would not trace cleanly. Create from image handles shapes like this.
        </Banner>
      ) : null}

      {!searchJobId && !showWorkspace ? <div className="empty-box"><h2>Search for a logo to extrude</h2><p>Candidate images appear here. Pick one to build it, then change depth, width and base plate or ask for edits.</p></div> : null}
      {searching && !images ? (
        <div role="status" aria-label="Loading images" className="grid-images">
          {Array.from({ length: 6 }, (_, i) => <div key={i} className="skel" style={{ height: 190, borderRadius: "var(--radius-xl)", background: "var(--surface-card)", border: "1px solid var(--border-subtle)" }} />)}
        </div>
      ) : null}
      {none ? (
        <div className="empty-box"><h2>No good logo images found</h2>
          <p>Nothing usable came back for “{searched}”. Add the brand name or the word “logo”, or upload your own image in Create from image.</p>
          <Link className="btn btn--ghost" to="/create" style={{ marginTop: 12 }}>Open Create from image</Link></div>
      ) : null}
      {images && images.length ? (
        <section className="stack" style={{ gap: 12 }} aria-label="Image results">
          <div className="mono muted" style={{ fontSize: 13 }}>Ranked by how well each image will extrude. Pick one.</div>
          <div className="grid-images">
            {images.map((img) => (
              <button key={img.url} type="button" className="image-btn" aria-pressed={selected?.url === img.url} onClick={() => void pick(img)} disabled={session.running}>
                <div className="thumb"><img src={img.url} alt="" loading="lazy" referrerPolicy="no-referrer" /></div>
                <div className="cap"><span style={{ fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{imageName(img.url)}</span>
                  <span className={img.flat ? "tag" : "tag tag--warn"}>{img.flat ? "Flat" : "Not flat"}</span></div>
              </button>
            ))}
          </div>
        </section>
      ) : null}

      {showWorkspace ? (
        <ModelWorkspace session={session}
          placeholder="No model yet. Pick a flat logo above."
          editHint="Describe a change, like: add a 4 mm hole for a keychain" />
      ) : null}
    </Shell>
  );
}
