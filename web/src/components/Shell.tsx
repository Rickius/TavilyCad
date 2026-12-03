import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useHealth } from "../lib/health";

const NAV = [
  { to: "/", label: "Search", end: true },
  { to: "/create", label: "Create" },
  { to: "/logo", label: "Logo" },
  { to: "/settings", label: "Settings" },
];

export function Shell({ children, search = false }: { children: ReactNode; search?: boolean }) {
  const { health, error } = useHealth();
  const keyState = (name: string) => (health ? (health.keys[name] ? "set" : "missing") : error ? "?" : "…");
  return (
    <div className="app">
      <div className={search ? "bg bg-ascii bg-ascii--tall" : "bg bg-ascii"} aria-hidden="true"><img src="/assets/ascii-world.jpg" alt="" /></div>
      {search ? <div className="bg bg-flower" aria-hidden="true"><img src="/assets/flower.jpg" alt="" /></div> : null}
      <div className="shell">
        <aside className="sidebar">
          <div className="brand"><span className="brand-mark" aria-hidden="true" />TavilyCAD</div>
          <nav className="nav" aria-label="Main">
            {NAV.map((n) => (
              <NavLink key={n.to} to={n.to} end={n.end}>{n.label}</NavLink>
            ))}
          </nav>
          <div className="keystatus">
            {["TAVILY_API_KEY", "NEBIUS_API_KEY"].map((k) => {
              const s = keyState(k);
              return (
                <div key={k}><span>{k}</span><span className={s === "set" ? "ok-text" : "bad-text"}>{s}</span></div>
              );
            })}
          </div>
        </aside>
        <main className={search ? "main main--search" : "main"}>{children}</main>
      </div>
    </div>
  );
}
