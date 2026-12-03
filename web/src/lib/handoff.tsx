import { createContext, useContext, useRef, type ReactNode } from "react";

export interface PendingModel { name: string; buffer: ArrayBuffer }

// Lets one screen (Logo) hand a generated model to another (Viewer) without a server round trip.
const Ctx = createContext<{ pending: React.MutableRefObject<PendingModel | null> } | null>(null);

export function HandoffProvider({ children }: { children: ReactNode }) {
  const pending = useRef<PendingModel | null>(null);
  return <Ctx.Provider value={{ pending }}>{children}</Ctx.Provider>;
}

export function useHandoff() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("HandoffProvider missing");
  return ctx.pending;
}
