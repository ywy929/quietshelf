import { useEffect, useState } from "react";
import { fetchCameras, type Camera } from "./api";
import { Card } from "./Card";

const EVERY_MS = 5000;

export function App() {
  const [cameras, setCameras] = useState<Camera[] | null>(null);
  const [down, setDown] = useState(false);

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const got = await fetchCameras();
        if (live) {
          setCameras(got);
          setDown(false);
        }
      } catch {
        if (live) setDown(true);
      }
      if (live) timer = setTimeout(poll, EVERY_MS);
    }
    void poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, []);

  return (
    <div className="page">
      <header className="masthead">
        <h1>Larder &amp; Loaf</h1>
        <p>Is the shelf stocked? One look, with the faces the pipeline finds covered.</p>
      </header>
      {down && (
        <p className="banner" role="alert">
          Can't reach the shop right now. The page keeps trying every few seconds.
        </p>
      )}
      <main>
        {cameras === null && !down && <p className="quiet">Looking for cameras…</p>}
        {cameras?.map((c) => <Card key={c.device} camera={c} />)}
      </main>
      <footer>No alerts are sent on stock state; this page is where it shows.</footer>
    </div>
  );
}
