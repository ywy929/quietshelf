export type CameraState = {
  device: string;
  scene: string;
  powered: boolean;
  provisioned: boolean;
  settings: { cooldown_s: number; tick_s: number } | null;
  sleep: { alarmAt: number | null; motion: boolean; cooldown: boolean } | null;
  boots: number;
  uploadFailures: number;
  telemetryFailures: number;
  framesLost: number;
  battery: { mv: number; pct: number } | null;
  power: { profile: string; speed: number };
  drift: { perSleepS: number; offsetS: number };
  faults: string[];
  floorOn: boolean;
};

export type LogEntry = { t: number; event: string; [detail: string]: unknown };

export async function getJson<T>(url: string): Promise<T> {
  const reply = await fetch(url, { cache: "no-store" });
  if (!reply.ok) throw new Error(`${url} answered ${reply.status}`);
  return (await reply.json()) as T;
}

export async function post(url: string, body?: unknown): Promise<void> {
  const init: RequestInit = { method: "POST" };
  if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = { "Content-Type": "application/json" };
  }
  const reply = await fetch(url, init);
  if (!reply.ok) throw new Error(`${url} answered ${reply.status}`);
}
