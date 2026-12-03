import type { ReactNode } from "react";

const COLORS = { error: "var(--color-pink)", info: "var(--color-light-blue)", ok: "var(--color-green)" };

export function Banner({
  kind = "error", title, children, action, detail,
}: {
  kind?: "error" | "info" | "ok";
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  detail?: string;
}) {
  const cls = kind === "info" ? "banner banner--info" : kind === "ok" ? "banner banner--ok" : "banner";
  return (
    <div className={cls} role="alert">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" style={{ color: COLORS[kind] }}>
        <path d="M12 3l10 18H2L12 3z" /><path d="M12 10v5M12 18h.01" />
      </svg>
      <div className="banner-body">
        <div><strong>{title}</strong> {children}</div>
        {detail ? <pre>{detail}</pre> : null}
      </div>
      {action}
    </div>
  );
}
