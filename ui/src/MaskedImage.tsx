import { useEffect, useRef, useState } from "react";

const TRIES = 3;
const WAIT_MS = 2000;

/** A signed link can be minted a moment before its object is readable (§9.3), so a picture that
 * fails asks for a fresh link: up to three times, two seconds apart. */
export function MaskedImage({ src, alt, onRefresh }: { src: string; alt: string; onRefresh: () => void }) {
  const [tries, setTries] = useState(0);
  const [failed, setFailed] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  function onError() {
    if (tries >= TRIES) {
      setFailed(true);
      return;
    }
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      setTries((t) => t + 1);
      onRefresh();
    }, WAIT_MS);
  }

  function onLoad() {
    setTries(0);
    setFailed(false);
  }

  return (
    <figure className="picture">
      <img src={src} alt={alt} onError={onError} onLoad={onLoad} />
      {failed && <figcaption className="picture-failed">The picture could not be loaded.</figcaption>}
    </figure>
  );
}
