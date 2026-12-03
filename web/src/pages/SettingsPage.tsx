import { useEffect, useState, type FormEvent } from "react";
import { Shell } from "../components/Shell";
import { Banner } from "../components/Banner";
import { ActivityLog } from "../components/ActivityLog";
import { api, type Settings, type SiteTestOutput } from "../lib/api";
import { useHealth } from "../lib/health";
import { useJob } from "../lib/useJob";

const KEYS = [
  { name: "TAVILY_API_KEY", use: "Search and image search", help: "https://app.tavily.com" },
  { name: "NEBIUS_API_KEY", use: "Token Factory access", help: "https://tokenfactory.nebius.com" },
  { name: "NEBIUS_VISION_MODEL", use: "Model that reads your images", help: "/api/models" },
  { name: "NEBIUS_CODE_MODEL", use: "Model that writes the CadQuery code", help: "/api/models" },
];

export default function SettingsPage() {
  const { health, refresh } = useHealth();
  const [vol, setVol] = useState<string[]>(["", "", ""]);
  const [units, setUnits] = useState<"mm" | "in">("mm");
  const [bad, setBad] = useState<boolean[]>([false, false, false]);
  const [state, setState] = useState<"idle" | "saved" | "invalid">("idle");
  const [serverError, setServerError] = useState<string | null>(null);
  const [saved, setSaved] = useState<Settings | null>(null);
  const [sourceError, setSourceError] = useState<string | null>(null);
  const [testJobId, setTestJobId] = useState<string | null>(null);
  const test = useJob<SiteTestOutput>(testJobId);

  const load = () => api.getSettings().then((s) => { setSaved(s); setVol(s.build_volume_mm.map(String)); setUnits(s.units); setBad([false, false, false]); setState("idle"); });
  useEffect(() => { void load(); }, []);

  async function saveSources(enabled: string[], includeOther: boolean) {
    if (!saved) return;
    setSourceError(null);
    try {
      const next = await api.saveSettings({ build_volume_mm: saved.build_volume_mm, units: saved.units, enabled_sites: enabled, include_other: includeOther });
      setSaved(next);
      refresh();
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : "Could not save.");
    }
  }

  const enabled = saved?.enabled_sites ?? [];
  const toggleSite = (key: string) => saveSources(enabled.includes(key) ? enabled.filter((k) => k !== key) : [...enabled, key], saved?.include_other ?? true);

  async function save(e: FormEvent) {
    e.preventDefault();
    const nums = vol.map((v) => parseFloat(v));
    const flags = nums.map((n) => !Number.isFinite(n) || n <= 0);
    setBad(flags);
    if (flags.some(Boolean)) { setState("invalid"); return; }
    try {
      await api.saveSettings({ build_volume_mm: nums as [number, number, number], units, enabled_sites: saved?.enabled_sites, include_other: saved?.include_other });
      setState("saved");
      setServerError(null);
      refresh();
    } catch (err) {
      setState("invalid");
      setServerError(err instanceof Error ? err.message : "Could not save.");
    }
  }

  const missingTavily = health !== null && !health.keys.TAVILY_API_KEY;
  const axes = ["X (width)", "Y (depth)", "Z (height)"];

  return (
    <Shell>
      <h1 className="page-title">Settings</h1>
      {missingTavily ? <Banner title="Tavily API key is missing.">Search is turned off. Add TAVILY_API_KEY to your .env file and restart the app.</Banner> : null}
      {state === "saved" ? <Banner kind="ok" title="Settings saved.">The new build volume applies to the next printability check.</Banner> : null}
      {state === "invalid" ? <Banner title="Settings were not saved.">{serverError ?? "Fix the highlighted field and try again."}</Banner> : null}
      <section className="settings-card" aria-labelledby="keys">
        <div><h2 id="keys">API keys</h2><p className="lede">Keys and model names live in your <span className="mono" style={{ color: "#E6E3DC" }}>.env</span> file, so there is nothing to enter here. Restart the app after changing them.</p></div>
        <ul className="stack" style={{ gap: 12 }}>
          {KEYS.map((k) => {
            const set = health?.keys[k.name];
            return (
              <li key={k.name} className="keyrow">
                <div className="grow"><span className="name">{k.name}</span><span className="use">{k.use}</span></div>
                {set ? <span className="pill">Set</span> : <span className="pill pill--bad">{health ? "Missing" : "…"}</span>}
                {health && !set ? <a href={k.help} target="_blank" rel="noopener noreferrer" style={{ fontSize: 13 }}>{k.help.startsWith("/") ? "List model IDs" : "How to get a key"}</a> : null}
              </li>
            );
          })}
        </ul>
      </section>
      <section className="settings-card" aria-labelledby="sources">
        <div><h2 id="sources">Search sources</h2><p className="lede">Choose which model sites Search queries. A site you switch off is not searched, which also saves Tavily credits. Use Test sites to check that each one returns model pages.</p></div>
        {sourceError ? <Banner title="Could not change sources.">{sourceError}</Banner> : null}
        <ul className="stack" style={{ gap: 10 }}>
          {(health?.sites ?? []).map((site) => {
            const result = test.job?.result?.sites[site.key];
            return (
              <li key={site.key} className="keyrow">
                <div className="grow">
                  <span id={`s-${site.key}`} className="name">{site.label}</span>
                  {result ? (
                    <span className="use">
                      {result.error ? `Test failed: ${result.error}` : result.count ? <>Test: {result.count} model pages · <a href={result.sample ?? "#"} target="_blank" rel="noopener noreferrer">example</a></> : "Test: no model pages returned"}
                    </span>
                  ) : null}
                </div>
                {result && result.count === 0 && enabled.includes(site.key) ? <button type="button" className="btn btn--ghost btn--sm" onClick={() => void toggleSite(site.key)}>Turn off</button> : null}
                <button type="button" className="switch" role="switch" aria-checked={enabled.includes(site.key)} aria-labelledby={`s-${site.key}`} onClick={() => void toggleSite(site.key)} />
              </li>
            );
          })}
          <li className="keyrow">
            <div className="grow"><span id="s-other" className="name">Include other sites</span><span className="use">Also search the open web; a Token Factory model keeps pages that look like model downloads</span></div>
            <button type="button" className="switch" role="switch" aria-checked={saved?.include_other ?? true} aria-labelledby="s-other" onClick={() => void saveSources(enabled, !(saved?.include_other ?? true))} />
          </li>
        </ul>
        <div className="actions">
          <button type="button" className="btn btn--ghost btn--lg" disabled={test.running || missingTavily} onClick={async () => { try { setTestJobId((await api.testSites()).job_id); } catch (e) { setSourceError(e instanceof Error ? e.message : "Could not start the test."); } }}>
            {test.running ? "Testing…" : "Test sites"}
          </button>
          <span className="muted" style={{ fontSize: 13 }}>Runs one Tavily search per site (about 8 searches).</span>
        </div>
        {testJobId ? <ActivityLog events={test.job?.events ?? []} running={test.running} title="Activity · site test" /> : null}
      </section>
      <form className="settings-card" aria-labelledby="build" onSubmit={save} noValidate>
        <div><h2 id="build">Build volume</h2><p className="lede">Your printer’s maximum size. Models larger than this get a warning in the printability checks.</p></div>
        <div className="axes">
          {axes.map((label, i) => (
            <div className="field" key={label}>
              <label htmlFor={`b${i}`}>{label}</label>
              <div className={`input-wrap${bad[i] ? " is-error" : ""}`}>
                <input id={`b${i}`} type="number" value={vol[i]} aria-invalid={bad[i]} onChange={(e) => setVol((v) => v.map((x, j) => (j === i ? e.target.value : x)))} />
                <span className="unit">mm</span>
              </div>
              {bad[i] ? <span className="field-error" role="alert">Enter a number greater than 0.</span> : null}
            </div>
          ))}
        </div>
        <div className="stack" style={{ gap: 8 }}>
          <div id="units" style={{ fontWeight: 600 }}>Default units</div>
          <div className="seg seg--lg" role="group" aria-labelledby="units" style={{ alignSelf: "flex-start" }}>
            <button type="button" aria-pressed={units === "mm"} onClick={() => setUnits("mm")}>mm</button>
            <button type="button" aria-pressed={units === "in"} onClick={() => setUnits("in")}>in</button>
          </div>
        </div>
        <div className="actions">
          <button type="submit" className="btn btn--primary btn--lg">Save settings</button>
          <button type="button" className="btn btn--ghost btn--lg" onClick={() => void load()}>Reset</button>
        </div>
      </form>
    </Shell>
  );
}
