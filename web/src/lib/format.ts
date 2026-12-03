export type Units = "mm" | "in";

export function fmtLength(mm: number, units: Units): string {
  return units === "in" ? `${(mm / 25.4).toFixed(2)} in` : `${mm.toFixed(1)} mm`;
}

export function fmtInt(n: number): string {
  return n.toLocaleString("en-US");
}

export function sliderStep(p: { value: number; min: number; max: number }): number {
  const range = p.max - p.min;
  if (Number.isInteger(p.value) && Number.isInteger(p.min) && range >= 20) return 1;
  return range > 20 ? 0.5 : 0.1;
}

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}
