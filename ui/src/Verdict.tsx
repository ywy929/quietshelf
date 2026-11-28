import type { VerdictFile } from "./api";
import { stateWord } from "./words";

export function Verdict({ verdict }: { verdict: VerdictFile | null }) {
  if (verdict === null) {
    return (
      <div className="verdict judging" aria-live="polite">
        <span className="state">Judging…</span>
        <p className="sentence">The picture is in; the verdict follows in a few seconds.</p>
      </div>
    );
  }
  const error = verdict.state === "error";
  return (
    <div className={`verdict state-${verdict.state}${error ? " dimmed" : ""}`} aria-live="polite">
      <span className="state">{stateWord(verdict.state)}</span>
      {error ? (
        <p className="sentence">The shelf could not be judged this time; the picture is still current.</p>
      ) : (
        <>
          <span className="confidence">{Math.round(verdict.confidence * 100)}% sure</span>
          <p className="sentence">{verdict.sentence}</p>
        </>
      )}
    </div>
  );
}
