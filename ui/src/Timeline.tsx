import type { TimelineEvent } from "./api";
import { clock, stateWord } from "./words";

function describe(e: TimelineEvent): string | null {
  if (e.kind === "verdict") {
    const pct = e.bare_pct === null ? "" : ` · ${e.bare_pct}% bare`;
    return e.state === "error" ? "Could not judge the shelf" : `Judged ${stateWord(e.state).toLowerCase()}${pct}`;
  }
  if (e.occluded) return "Something in front of the lens";
  if (e.flip) return e.changed ? "The shelf changed" : "Back as it was stocked";
  return null; // a quiet reading is not an event
}

const MAX_ROWS = 12;

/** Events arrive newest first. A verdict is worth a row only when the state differs from the
 * verdict before it: a frame a minute would otherwise bury the changes. */
function changes(events: TimelineEvent[]): TimelineEvent[] {
  let last: string | null = null;
  const kept: TimelineEvent[] = [];
  for (const e of [...events].reverse()) {
    if (e.kind === "verdict") {
      if (e.state === last) continue;
      last = e.state;
    }
    kept.push(e);
  }
  return kept.reverse();
}

export function Timeline({ events }: { events: TimelineEvent[] }) {
  const all = changes(events).flatMap((e) => {
    const text = describe(e);
    return text === null ? [] : [{ at: e.at, text, key: `${e.kind}-${e.at}` }];
  });
  const rows = all.slice(0, MAX_ROWS);
  const earlier = all.length - rows.length;
  return (
    <section className="timeline" aria-label="Today">
      <h3>Today</h3>
      {rows.length === 0 ? (
        <p className="quiet">Nothing has happened at this shelf in the last day.</p>
      ) : (
        <ol>
          {rows.map((r) => (
            <li key={r.key}>
              <time>{clock(r.at)}</time>
              <span>{r.text}</span>
            </li>
          ))}
        </ol>
      )}
      {earlier > 0 && <p className="quiet">{`and ${earlier} earlier`}</p>}
    </section>
  );
}
