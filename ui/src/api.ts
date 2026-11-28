export type VerdictFile = {
  key: string;
  state: string;
  bare_pct: number | null;
  confidence: number;
  sentence: string;
  processed_at: string;
};

export type Snapshot = {
  key: string;
  captured_at: number | null;
  image_url: string;
  verdict_url: string;
  verdict: VerdictFile | null;
};

export type Reading = {
  captured_at: number;
  trigger: string;
  firmware: string;
  battery_mv: number | null;
  battery_pct: number | null;
  rssi: number;
  cooldown_s: number;
  tick_s: number;
  upload_failures: number;
  telemetry_failures: number;
  boots: number;
  changed: boolean | null;
  flip: boolean | null;
  occluded: boolean | null;
  regions: number | null;
};

export type Camera = { device: string; reading: Reading | null; quiet_since: number | null; snapshot: Snapshot | null };

export type TimelineEvent =
  | { kind: "reading"; at: number; trigger: string; changed: boolean | null; flip: boolean | null; occluded: boolean | null; regions: number | null; battery_pct: number | null }
  | { kind: "verdict"; at: number; state: string; bare_pct: number | null; confidence: number; key: string };

export class Unreachable extends Error {}

async function get<T>(path: string): Promise<T> {
  let reply: Response;
  try {
    reply = await fetch(path, { cache: "no-store" });
  } catch {
    throw new Unreachable("The page cannot reach the shop.");
  }
  if (!reply.ok) throw new Unreachable(`The shop answered ${reply.status}.`);
  return (await reply.json()) as T;
}

export const fetchCameras = () => get<Camera[]>("/api/cameras");
export const fetchSnapshot = (device: string) => get<Snapshot>(`/api/cameras/${encodeURIComponent(device)}/snapshot`);
export const fetchTimeline = (device: string) => get<TimelineEvent[]>(`/api/cameras/${encodeURIComponent(device)}/timeline?hours=24`);
