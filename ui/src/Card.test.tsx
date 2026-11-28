import { act, fireEvent, render, screen } from "@testing-library/react";
import type { Camera, Snapshot } from "./api";
import { Card } from "./Card";

const AT = new Date(2026, 10, 29, 8, 41).getTime() / 1000;

function snap(key: string, url: string): Snapshot {
  // A fresh object on every poll, as JSON parsing gives.
  return {
    key,
    captured_at: AT,
    image_url: url,
    verdict_url: `${url}.v`,
    verdict: { key, state: "stocked", bare_pct: 11, confidence: 0.9, sentence: "About 11% of the shelf shows the wall.", processed_at: "2026-11-29T08:41:30Z" },
  };
}

function camera(s: Snapshot | null): Camera {
  return { device: "cam-harbour-1", reading: null, quiet_since: null, snapshot: s };
}

beforeEach(() => vi.stubGlobal("fetch", vi.fn(async () => new Response("[]"))));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test("the same judged frame keeps its picture though every poll brings a new link", () => {
  const { rerender } = render(<Card camera={camera(snap("k1", "http://x/k1?sig=1"))} />);
  rerender(<Card camera={camera(snap("k1", "http://x/k1?sig=2"))} />);
  rerender(<Card camera={camera(snap("k1", "http://x/k1?sig=3"))} />);
  expect(screen.getByRole("img")).toHaveAttribute("src", "http://x/k1?sig=1");
  rerender(<Card camera={camera(snap("k2", "http://x/k2?sig=4"))} />);
  expect(screen.getByRole("img")).toHaveAttribute("src", "http://x/k2?sig=4");
});

test("the card says when the picture was taken", () => {
  render(<Card camera={camera(snap("k1", "http://x/k1"))} />);
  expect(screen.getByText("Picture taken 08:41")).toBeInTheDocument();
});

test("a new frame gets its own tries after an old one gave up", () => {
  vi.useFakeTimers();
  const { rerender } = render(<Card camera={camera(snap("k1", "http://x/k1"))} />);
  for (let i = 0; i < 4; i++) {
    fireEvent.error(screen.getByRole("img"));
    act(() => vi.advanceTimersByTime(2000));
  }
  expect(screen.getByText(/could not be loaded/i)).toBeInTheDocument();
  rerender(<Card camera={camera(snap("k2", "http://x/k2"))} />);
  expect(screen.queryByText(/could not be loaded/i)).not.toBeInTheDocument();
  fireEvent.error(screen.getByRole("img"));
  act(() => vi.advanceTimersByTime(2000));
  expect(screen.queryByText(/could not be loaded/i)).not.toBeInTheDocument();
});

test("the page does not promise more than the pipeline does", () => {
  render(<Card camera={camera(snap("k1", "http://x/k1"))} />);
  expect(screen.getByRole("img").getAttribute("alt")).not.toMatch(/any faces covered/);
});
