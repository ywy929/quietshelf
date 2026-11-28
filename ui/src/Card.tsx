import { useEffect, useState } from "react";
import { fetchSnapshot, fetchTimeline, type Camera, type Snapshot, type TimelineEvent } from "./api";
import { MaskedImage } from "./MaskedImage";
import { Timeline } from "./Timeline";
import { Verdict } from "./Verdict";
import { batteryWord, clock, every, signalWord } from "./words";

const PLACES: Record<string, string> = { "cam-harbour-1": "Harbour Street, tinned goods" };

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="tile">
      <span className="tile-label">{label}</span>
      <span className="tile-value">{value}</span>
      {note && <span className="tile-note">{note}</span>}
    </div>
  );
}

/** The same frame with the same verdict, whatever link it came with: every poll parses fresh
 * objects and signs a fresh link, so identity says nothing. */
function sameFrame(a: Snapshot | null, b: Snapshot | null): boolean {
  if (a === null || b === null) return false;
  return a.key === b.key && a.verdict?.processed_at === b.verdict?.processed_at && a.verdict?.state === b.verdict?.state;
}

export function Card({ camera }: { camera: Camera }) {
  const [fresh, setFresh] = useState<Snapshot | null>(null);
  const [events, setEvents] = useState<TimelineEvent[]>([]);
  const polled = camera.snapshot;
  // A new link arrives on every poll; the picture changes only when the frame does.
  const [shown, setShown] = useState<Snapshot | null>(polled);
  useEffect(() => {
    setShown((old) => (sameFrame(old, polled) ? old : polled));
  }, [polled]);
  useEffect(() => {
    if (fresh) setShown(fresh);
  }, [fresh]);
  const snap = shown;
  useEffect(() => {
    let live = true;
    fetchTimeline(camera.device)
      .then((e) => live && setEvents(e))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [camera.device, snap?.key, snap?.verdict?.state]);

  const r = camera.reading;
  const place = PLACES[camera.device] ?? camera.device;
  return (
    <article className="card" aria-label={place}>
      <header>
        <h2>{place}</h2>
        {camera.quiet_since !== null ? (
          <span className="quiet-badge">Quiet since {clock(camera.quiet_since)}</span>
        ) : (
          r && <span className="seen">Last heard {clock(r.captured_at)}</span>
        )}
      </header>
      <div className="body">
        {snap ? (
          <MaskedImage
            key={snap.key}
            src={snap.image_url}
            alt={`The shelf at ${place}; faces the pipeline found are covered`}
            onRefresh={() => fetchSnapshot(camera.device).then(setFresh).catch(() => undefined)}
          />
        ) : (
          <div className="picture empty-picture">No picture yet; the camera sends one when it wakes.</div>
        )}
        <div className="side">
          {snap?.captured_at != null && <p className="taken">{`Picture taken ${clock(snap.captured_at)}`}</p>}
          {snap && <Verdict verdict={snap.verdict} />}
          {r?.occluded && <p className="note">The last frame had something in front of the lens.</p>}
          {r && (
            <div className="tiles">
              <Tile
                label="Battery"
                value={r.battery_pct === null ? "no cell" : `${Math.round(r.battery_pct)}%`}
                note={r.battery_pct === null ? undefined : batteryWord(r.battery_pct)}
              />
              <Tile label="Signal" value={`−${Math.abs(r.rssi)} dBm · ${signalWord(r.rssi)}`} />
              <Tile label="Frame" value={every(r.tick_s, "tick")} />
              <Tile label="Rest after one" value={every(r.cooldown_s, "cooldown")} />
            </div>
          )}
          <Timeline events={events} />
        </div>
      </div>
    </article>
  );
}
