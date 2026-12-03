import type { MeshReport } from "../lib/api";

const LARGE = 1_000_000;

export function Checks({ report, buildVolume, pending }: {
  report: MeshReport | null; buildVolume: [number, number, number]; pending?: string;
}) {
  if (!report) return <p className="muted">{pending ?? "Checks appear once a model is loaded."}</p>;
  const [bx, by, bz] = buildVolume;
  const [w, d, h] = report.dimensions_mm;
  const wall = report.min_wall_thickness_mm;
  type Item = { tone: "ok" | "warn" | "muted"; title: string; body: string };
  const items: Item[] = [
    report.is_watertight
      ? { tone: "ok", title: "Watertight", body: "No open edges found." }
      : { tone: "warn", title: "Not watertight", body: "The mesh has open edges. Slicers may fail or leave gaps." },
    wall == null
      ? { tone: "muted", title: "Wall thickness", body: report.is_watertight ? "Could not be estimated." : "Not measured because the mesh is not watertight." }
      : wall < 0.8
        ? { tone: "warn", title: "Thin walls", body: `Thinnest wall is about ${wall.toFixed(1)} mm. Under 0.8 mm may not print.` }
        : { tone: "ok", title: "Wall thickness", body: `Thinnest wall is about ${wall.toFixed(1)} mm.` },
    report.fits_build_volume
      ? { tone: "ok", title: "Fits build volume", body: `Within ${bx} × ${by} × ${bz} mm.` }
      : { tone: "warn", title: "Too large for build volume", body: `Model is ${w.toFixed(0)} × ${d.toFixed(0)} × ${h.toFixed(0)} mm; the build volume is ${bx} × ${by} × ${bz} mm.` },
  ];
  if (report.triangle_count > LARGE)
    items.push({ tone: "warn", title: "Very large model", body: "Rendering may be slow. Consider simplifying the mesh." });
  return (
    <ul className="checks">
      {items.map((it) => (
        <li key={it.title}>
          <span className={`dot${it.tone === "warn" ? " dot--warn" : it.tone === "muted" ? " dot--muted" : ""}`} aria-hidden="true">
            {it.tone === "ok" ? "✓" : it.tone === "warn" ? "!" : "–"}
          </span>
          <span><strong>{it.title}</strong><span>{it.body}</span></span>
        </li>
      ))}
    </ul>
  );
}
