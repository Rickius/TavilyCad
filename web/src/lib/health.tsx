import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, type Health } from "./api";

interface HealthCtx { health: Health | null; error: string | null; refresh: () => void }
const Ctx = createContext<HealthCtx>({ health: null, error: null, refresh: () => {} });

export function HealthProvider({ children }: { children: ReactNode }) {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(() => {
    api.health().then((h) => { setHealth(h); setError(null); }).catch((e) => setError(e.message));
  }, []);
  useEffect(refresh, [refresh]);
  return <Ctx.Provider value={{ health, error, refresh }}>{children}</Ctx.Provider>;
}

export const useHealth = () => useContext(Ctx);
