import { render, screen } from "@testing-library/react";
import { App } from "./App";
import type { Camera } from "./api";

const NOW = new Date(2026, 10, 29, 9, 0).getTime();

function camera(over: Partial<Camera> = {}): Camera {
  return {
    device: "cam-harbour-1",
    quiet_since: null,
    reading: { captured_at: NOW / 1000 - 120, trigger: "timer", firmware: "qs-1.0", battery_mv: 4100, battery_pct: 88.5, rssi: -64, cooldown_s: 900, tick_s: 3600, upload_failures: 0, telemetry_failures: 0, boots: 4, changed: false, flip: false, occluded: false, regions: 0 },
    snapshot: { key: "redacted/cam-harbour-1/20261129/a.jpg", captured_at: NOW / 1000 - 120, image_url: "http://127.0.0.1:8560/shelf/a.jpg", verdict_url: "v", verdict: { key: "k", state: "stocked", bare_pct: 11, confidence: 0.9, sentence: "About 11% of the shelf shows the wall.", processed_at: "2026-11-29T08:59:00Z" } },
    ...over,
  };
}

function stubFetch(cameras: Camera[] | "down") {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (cameras === "down") return new Response(JSON.stringify({ error: "The shop's records cannot be reached." }), { status: 503 });
      if (url.includes("/timeline")) return new Response("[]");
      return new Response(JSON.stringify(cameras));
    }),
  );
}

beforeEach(() => vi.setSystemTime(NOW));
afterEach(() => vi.unstubAllGlobals());

test("a camera's card shows its picture, verdict and tiles", async () => {
  stubFetch([camera()]);
  render(<App />);
  expect(await screen.findByText("Stocked")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: /shelf at harbour street/i })).toHaveAttribute("src", "http://127.0.0.1:8560/shelf/a.jpg");
  expect(screen.getByText("89%")).toBeInTheDocument();
  expect(screen.getByText("−64 dBm · good")).toBeInTheDocument();
  expect(screen.getByText("every 1 h")).toBeInTheDocument();
  expect(screen.getByText("15 min")).toBeInTheDocument();
});

test("a camera gone quiet says since when", async () => {
  stubFetch([camera({ quiet_since: NOW / 1000 - 3 * 3600 })]);
  render(<App />);
  expect(await screen.findByText(/quiet since 06:00/i)).toBeInTheDocument();
});

test("with the shop's records out of reach the page says so", async () => {
  stubFetch("down");
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent(/can't reach the shop/i);
});

test("a camera with no picture yet says it is waiting for one", async () => {
  stubFetch([camera({ snapshot: null })]);
  render(<App />);
  expect(await screen.findByText(/no picture yet/i)).toBeInTheDocument();
});


test("the masthead does not promise that every face is covered", async () => {
  stubFetch([camera()]);
  render(<App />);
  await screen.findByText("Stocked");
  expect(document.body.textContent).not.toMatch(/every face/i);
});
