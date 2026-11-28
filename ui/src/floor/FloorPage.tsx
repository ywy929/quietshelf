import { useEffect, useState, type FormEvent } from "react";
import { getJson, post, type CameraState, type LogEntry } from "./api";
import { tagRecord, type TagForm } from "./tag";

const SCENES = ["stocked", "one-taken", "half", "bare", "person", "person-passing", "person-leaning", "person-edge", "dim", "blocked", "no-shelf"];
const FAULTS: [string, string][] = [
  ["ap-down", "The access point is down"],
  ["cold-gateway", "The gateway starts cold"],
  ["lost-reply", "The next upload's reply is lost"],
  ["telemetry-down", "Telemetry cannot get through"],
  ["time-down", "Time servers do not answer"],
  ["bad-secret", "The camera's secret is wrong"],
  ["looping", "The firmware loops on its requests"],
];

// An emptied field is no number at all, not zero: the form refuses it.
const asNumber = (text: string): number => (text.trim() === "" ? Number.NaN : Number(text));

function hms(t: number): string {
  const d = new Date(t * 1000);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}.${String(d.getMilliseconds()).padStart(3, "0")}`;
}

function line(e: LogEntry): string {
  const detail = Object.entries(e)
    .filter(([k]) => k !== "t" && k !== "event")
    .map(([k, v]) => {
      if (k.endsWith("_at") && typeof v === "number") return `${k}=${hms(v).slice(0, 8)}`;
      return `${k}=${typeof v === "number" ? Math.round(v * 1000) / 1000 : String(v)}`;
    })
    .join(" ");
  return `${e.event}${detail ? ` ${detail}` : ""}`;
}

function usePolled<T>(url: string, everyMs: number): T | null {
  const [value, setValue] = useState<T | null>(null);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    async function tick() {
      try {
        const got = await getJson<T>(url);
        if (live) setValue(got);
      } catch {
        // keep the last answer; the page shows it as it was
      }
      if (live) timer = setTimeout(tick, everyMs);
    }
    void tick();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [url, everyMs]);
  return value;
}

export function FloorPage() {
  const state = usePolled<CameraState>("/camera/state", 2000);
  const log = usePolled<LogEntry[]>("/camera/log?limit=60", 2000);
  const health = usePolled<{ counts: Record<string, number> }>("/pipeline/health", 5000);
  const [form, setForm] = useState<TagForm>({ ssid: "", pass: "", sec: "psk", cooldown: 900, tick: 3600 });
  const [tagError, setTagError] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  const send = (url: string, body?: unknown) => {
    setFailed(null);
    post(url, body).catch(() => setFailed("The camera did not take that; it may be restarting."));
  };

  function writeTag(e: FormEvent) {
    e.preventDefault();
    const out = tagRecord(form);
    if ("error" in out) {
      setTagError(out.error);
      return;
    }
    setTagError(null);
    send("/camera/tag", { record: out.record });
  }

  const on = state?.floorOn ?? false;
  const counts = health?.counts ?? {};
  return (
    <div className="page floor">
      <header className="masthead">
        <h1>The floor</h1>
        <p>
          Break the camera's world and watch it cope. <a href="/">Back to the shelves</a>
        </p>
      </header>
      {state && !on && <p className="banner">The floor is switched off on this demo; the camera can be watched, not changed.</p>}
      {failed && <p className="banner" role="alert">{failed}</p>}

      <section className="panel" aria-label="The camera">
        <h2>The camera</h2>
        {state ? (
          <ul className="facts">
            <li>{state.powered ? (state.sleep ? (state.sleep.cooldown ? "resting" : "armed, asleep") : "awake") : "off"}</li>
            <li>{`boots ${state.boots}`}</li>
            <li>{`scene: ${state.scene}`}</li>
            <li>{`upload failures ${state.uploadFailures}, telemetry failures ${state.telemetryFailures}, frames lost ${state.framesLost}`}</li>
            <li>{state.battery ? `battery ${state.battery.pct.toFixed(1)}% (${state.battery.mv} mV)` : "no cell"}</li>
            <li>{`clock off by ${state.drift.offsetS} s`}</li>
          </ul>
        ) : (
          <p className="quiet">Waiting for the camera…</p>
        )}
        <p className="facts-line">{`Pipeline: ${counts.done ?? 0} done, ${counts.deferred ?? 0} deferred, ${counts.poisoned ?? 0} set aside, ${counts.ignored ?? 0} events ignored`}</p>
      </section>

      {on && state && (
        <>
          <section className="panel" aria-label="What it sees">
            <h2>What it sees</h2>
            <div className="buttons">
              {SCENES.map((kind) => (
                <button key={kind} type="button" aria-pressed={state.scene === kind} onClick={() => send("/camera/scene", { kind })}>
                  {kind}
                </button>
              ))}
            </div>
            <div className="buttons">
              <button type="button" className="primary" onClick={() => send("/camera/motion")}>Wave at it</button>
              <button type="button" onClick={() => send("/camera/power")}>Cut the power</button>
            </div>
          </section>

          <section className="panel" aria-label="Faults">
            <h2>Faults</h2>
            {FAULTS.map(([name, label]) => (
              <label key={name} className="toggle">
                <input type="checkbox" checked={state.faults.includes(name)} onChange={(e) => send("/camera/faults", { name, on: e.target.checked })} />
                {`${label} (${name})`}
              </label>
            ))}
            <div className="buttons">
              <button type="button" onClick={() => send("/camera/drift", { per_sleep_s: state.drift.perSleepS, jump_s: 310 })}>Jump the clock 310 s</button>
              <button type="button" onClick={() => send("/camera/drift", { per_sleep_s: 1, jump_s: 0 })}>Lose a second every sleep</button>
            </div>
            <label className="field">
              Hardware
              <select value={state.power.profile} onChange={(e) => send("/camera/battery", { profile: e.target.value, speed: state.power.speed })}>
                <option value="production">production module</option>
                <option value="board">development board</option>
              </select>
            </label>
          </section>

          <section className="panel" aria-label="The tag">
            <h2>Write the tag</h2>
            <form onSubmit={writeTag} className="tag-form">
              <label className="field">
                Network name
                <input value={form.ssid} onChange={(e) => setForm({ ...form, ssid: e.target.value })} />
              </label>
              <label className="field">
                Passphrase
                <input value={form.pass} onChange={(e) => setForm({ ...form, pass: e.target.value })} />
              </label>
              <label className="field">
                Security
                <select value={form.sec} onChange={(e) => setForm({ ...form, sec: e.target.value as "psk" | "open" })}>
                  <option value="psk">secured</option>
                  <option value="open">open</option>
                </select>
              </label>
              <label className="field">
                Rest after a frame (s)
                <input type="number" value={Number.isNaN(form.cooldown) ? "" : form.cooldown} onChange={(e) => setForm({ ...form, cooldown: asNumber(e.target.value) })} />
              </label>
              <label className="field">
                A frame every (s)
                <input type="number" value={Number.isNaN(form.tick) ? "" : form.tick} onChange={(e) => setForm({ ...form, tick: asNumber(e.target.value) })} />
              </label>
              {tagError && <p className="error">{tagError}</p>}
              <button type="submit">Write the tag</button>
              <p className="quiet">The camera reads the tag at its next power-on.</p>
            </form>
          </section>
        </>
      )}

      <section className="panel" aria-label="Serial log">
        <h2>Serial log</h2>
        <ol className="serial" role="log">
          {(log ?? []).map((e, i) => (
            <li key={`${e.t}-${i}`}>
              <time>{hms(e.t)}</time> {line(e)}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
