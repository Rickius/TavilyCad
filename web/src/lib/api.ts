export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, init);
  } catch {
    throw new ApiError("Cannot reach the TavilyCAD server. Is it running?", 0);
  }
  if (!res.ok) {
    let detail = await res.text();
    try {
      const parsed = JSON.parse(detail);
      detail = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail);
    } catch {
      /* plain text body */
    }
    throw new ApiError(detail || `Request failed (${res.status})`, res.status);
  }
  return res.json() as Promise<T>;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "content-type": "application/json" },
  body: JSON.stringify(body),
});

export interface SiteInfo { key: string; label: string; enabled: boolean }
export interface Health {
  keys: Record<string, boolean>;
  build_volume_mm: [number, number, number];
  units: "mm" | "in";
  include_other: boolean;
  sites: SiteInfo[];
}
export interface Settings {
  build_volume_mm: [number, number, number]; units: "mm" | "in"; enabled_sites?: string[]; include_other?: boolean;
}
export type Actor = "tavily" | "token_factory" | "local";
export interface ActivityEvent {
  id: number; ts: number; actor: Actor; action: string; detail: string;
  status: "running" | "done" | "error" | "cancelled"; duration_ms: number | null;
  meta: { model?: string; tokens?: number; query?: string; params?: string; endpoint?: string; [k: string]: unknown };
}
export interface SearchResult {
  title: string; url: string; snippet: string; source_site: string; source_label: string;
  kind: "site" | "web"; page_type: "model" | "collection" | null; thumbnail_url: string | null; score: number | null;
}
export interface SearchOutput {
  query: string; results: SearchResult[]; other: SearchResult[];
  site_status: Record<string, { count: number; status: "ok" | "empty" }>;
}
export interface SiteTestOutput { sites: Record<string, { count: number; sample: string | null; error: string | null }> }
export interface MeshReport {
  dimensions_mm: [number, number, number];
  triangle_count: number;
  is_watertight: boolean;
  min_wall_thickness_mm: number | null;
  fits_build_volume: boolean;
  warnings: string[];
}
export interface Param { name: string; value: number; min: number; max: number; unit: string }
export interface VersionSummary { version: number; instruction: string; timestamp: string; report: MeshReport; parent: number | null }
export interface ProjectState {
  id: string; kind: "image" | "logo"; source_url: string | null; events: ActivityEvent[]; height_mm: number; prompt: string; description: Record<string, unknown>;
  current_version: number | null; can_undo: boolean; can_redo: boolean;
  versions: VersionSummary[]; parameters: Param[]; report: MeshReport | null; script: string | null;
}
export interface Job<R = unknown> {
  id: string; project_id: string; status: "queued" | "running" | "done" | "failed" | "cancelled";
  stage: string; round: number; total_rounds: number; message: string; error: string | null;
  result: R | null; events: ActivityEvent[];
}
export interface LogoImage { url: string; description: string; flat: boolean; flat_score: number; width: number; height: number }

export const api = {
  health: () => request<Health>("/api/health"),
  getSettings: () => request<Settings>("/api/settings"),
  saveSettings: (s: Settings) => request<Settings>("/api/settings", json("PUT", s)),
  search: (query: string, includeOther: boolean) => request<{ job_id: string }>("/api/search", json("POST", { query, include_other: includeOther })),
  testSites: () => request<{ job_id: string }>("/api/sites/test", json("POST", {})),
  logoImages: (query: string) => request<{ job_id: string }>("/api/logo-images", json("POST", { query })),
  createLogoProject: (url: string) => request<{ project_id: string; job_id: string }>("/api/projects/from-logo", json("POST", { url })),
  createProject: (image: File, heightMm: number) => {
    const form = new FormData();
    form.set("height_mm", String(heightMm));
    form.set("image", image);
    return request<{ project_id: string; job_id: string }>("/api/projects", { method: "POST", body: form });
  },
  getJob: <R = unknown>(id: string) => request<Job<R>>(`/api/jobs/${id}`),
  cancelJob: (id: string) => request<{ ok: boolean }>(`/api/jobs/${id}/cancel`, { method: "POST" }),
  getProject: (id: string) => request<ProjectState>(`/api/projects/${id}`),
  edit: (id: string, instruction: string) => request<{ job_id: string }>(`/api/projects/${id}/edit`, json("POST", { instruction })),
  setParams: (id: string, values: Record<string, number>) => request<ProjectState>(`/api/projects/${id}/params`, json("POST", { values })),
  undo: (id: string) => request<ProjectState>(`/api/projects/${id}/undo`, { method: "POST" }),
  redo: (id: string) => request<ProjectState>(`/api/projects/${id}/redo`, { method: "POST" }),
  restore: (id: string, version: number) => request<ProjectState>(`/api/projects/${id}/versions/${version}/restore`, { method: "POST" }),
  analyze: (file: Blob, name: string) => {
    const form = new FormData();
    form.set("file", file, name);
    return request<MeshReport>("/api/analyze", { method: "POST", body: form });
  },
  modelUrl: (id: string, version: number, kind: "stl" | "step") => `/api/projects/${id}/versions/${version}/model.${kind}`,
  referenceUrl: (id: string) => `/api/projects/${id}/reference`,
};
