export function signalWord(rssi: number): string {
  if (rssi >= -60) return "strong";
  if (rssi >= -70) return "good";
  if (rssi >= -80) return "weak";
  return "poor";
}

export function batteryWord(pct: number): string {
  if (pct >= 30) return "fine";
  if (pct >= 10) return "change soon";
  return "change now";
}

export function every(seconds: number, kind: "tick" | "cooldown"): string {
  if (seconds === 0) return kind === "tick" ? "off" : "none (demo)";
  const minutes = Math.round(seconds / 60);
  const text = minutes % 60 === 0 ? `${minutes / 60} h` : `${minutes} min`;
  return kind === "tick" ? `every ${text}` : text;
}

const STATES: Record<string, string> = {
  stocked: "Stocked",
  partial: "Partly empty",
  empty: "Empty",
  error: "Could not judge",
};

// Consumers must tolerate states they do not know yet (§7.8): show them as they come.
export const stateWord = (state: string): string => STATES[state] ?? state;

export function clock(epochS: number): string {
  const d = new Date(epochS * 1000);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}
