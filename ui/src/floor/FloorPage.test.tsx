import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FloorPage } from "./FloorPage";
import { tagRecord } from "./tag";

const STATE = {
  device: "cam-harbour-1",
  scene: "stocked",
  powered: true,
  provisioned: true,
  settings: { cooldown_s: 0, tick_s: 60 },
  sleep: { alarmAt: 1_800_000_060, motion: true, cooldown: false },
  boots: 7,
  uploadFailures: 1,
  telemetryFailures: 0,
  framesLost: 1,
  battery: { mv: 4100, pct: 91.2 },
  power: { profile: "production", speed: 1 },
  drift: { perSleepS: 0, offsetS: 0 },
  faults: ["ap-down"],
  floorOn: true,
};
const LOG = [
  { t: 1_800_000_000.5, event: "captured", trigger: "motion", bytes: 94668 },
  { t: 1_800_000_004.2, event: "cycle-failed", reason: "wifi" },
  { t: 1_800_000_005, event: "sleep", alarm_at: 1_800_000_065, motion: true },
];

type Call = { url: string; method: string; body: unknown };
let calls: Call[];

function stub(state: object = STATE) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (method === "POST") {
        calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : null });
        return new Response(JSON.stringify({ queued: true, state }), { status: 202 });
      }
      if (url.startsWith("/camera/log")) return new Response(JSON.stringify(LOG));
      if (url.startsWith("/pipeline/health")) return new Response(JSON.stringify({ status: "ok", counts: { done: 12, deferred: 1, ignored: 24 } }));
      return new Response(JSON.stringify(state));
    }),
  );
}

afterEach(() => vi.unstubAllGlobals());

test("the camera's state and its serial log are shown", async () => {
  stub();
  render(<FloorPage />);
  expect(await screen.findByText("boots 7")).toBeInTheDocument();
  const log = screen.getByRole("log");
  expect(within(log).getByText(/captured trigger=motion bytes=94668/)).toBeInTheDocument();
  expect(within(log).getByText(/cycle-failed reason=wifi/)).toBeInTheDocument();
  const alarm = new Date(1_800_000_065 * 1000);
  const two = (n: number) => String(n).padStart(2, "0");
  expect(within(log).getByText(`sleep alarm_at=${two(alarm.getHours())}:${two(alarm.getMinutes())}:${two(alarm.getSeconds())} motion=true`, { exact: false })).toBeInTheDocument();
  expect(await screen.findByText(/12 done/)).toBeInTheDocument();
});

test("each control sends its request", async () => {
  stub();
  const user = userEvent.setup();
  render(<FloorPage />);
  await screen.findByText("boots 7");
  await user.click(screen.getByRole("button", { name: "Wave at it" }));
  await user.click(screen.getByRole("button", { name: "bare" }));
  await user.click(screen.getByRole("button", { name: "Cut the power" }));
  await user.click(screen.getByRole("checkbox", { name: /telemetry-down/ }));
  await user.click(screen.getByRole("checkbox", { name: /ap-down/ }));
  await user.click(screen.getByRole("button", { name: "Jump the clock 310 s" }));
  await user.selectOptions(screen.getByLabelText("Hardware"), "board");
  await waitFor(() => expect(calls).toHaveLength(7));
  expect(calls.map((c) => [c.url, c.body])).toEqual([
    ["/camera/motion", null],
    ["/camera/scene", { kind: "bare" }],
    ["/camera/power", null],
    ["/camera/faults", { name: "telemetry-down", on: true }],
    ["/camera/faults", { name: "ap-down", on: false }],
    ["/camera/drift", { per_sleep_s: 0, jump_s: 310 }],
    ["/camera/battery", { profile: "board", speed: 1 }],
  ]);
});

test("the tag form writes a record within the tag's rules", async () => {
  stub();
  const user = userEvent.setup();
  render(<FloorPage />);
  await screen.findByText("boots 7");
  await user.type(screen.getByLabelText("Network name"), "x".repeat(33));
  await user.click(screen.getByRole("button", { name: "Write the tag" }));
  expect(screen.getByText(/1 to 32 characters/)).toBeInTheDocument();
  expect(calls).toHaveLength(0);
  await user.clear(screen.getByLabelText("Network name"));
  await user.type(screen.getByLabelText("Network name"), "Harbour Street");
  await user.type(screen.getByLabelText("Passphrase"), "tins-and-loaves");
  await user.click(screen.getByRole("button", { name: "Write the tag" }));
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0]).toEqual({ url: "/camera/tag", method: "POST", body: { record: "v=1\nssid=Harbour Street\npass=tins-and-loaves\nsec=psk\ncooldown=900\ntick=3600\n" } });
});

test("the record rules", () => {
  const ok = { ssid: "Shop", pass: "", sec: "open" as const, cooldown: 0, tick: 60 };
  expect(tagRecord(ok)).toEqual({ record: "v=1\nssid=Shop\nsec=open\ncooldown=0\ntick=60\n" });
  expect(tagRecord({ ...ok, sec: "psk" })).toEqual({ error: "A secured network needs a passphrase of 1 to 63 characters." });
  expect(tagRecord({ ...ok, tick: 30 })).toEqual({ error: "A frame every 60 to 86,400 seconds, or 0 for none." });
  expect(tagRecord({ ...ok, cooldown: 3601 })).toEqual({ error: "A rest of 0 to 3,600 seconds." });
  expect(tagRecord({ ...ok, ssid: "a\nb" })).toEqual({ error: "The network name cannot hold a line break." });
});

test("the record is what the camera will read: values trimmed as the camera trims them", () => {
  const ok = { ssid: "Shop", pass: "", sec: "open" as const, cooldown: 0, tick: 60 };
  expect(tagRecord({ ...ok, ssid: "  Shop  " })).toEqual({ record: "v=1\nssid=Shop\nsec=open\ncooldown=0\ntick=60\n" });
  expect(tagRecord({ ...ok, ssid: "   " })).toEqual({ error: "A network name of 1 to 32 characters." });
  expect(tagRecord({ ...ok, sec: "psk", pass: "     " })).toEqual({ error: "A secured network needs a passphrase of 1 to 63 characters." });
  expect(tagRecord({ ...ok, sec: "psk", pass: " tins and loaves " })).toEqual({ record: "v=1\nssid=Shop\npass=tins and loaves\nsec=psk\ncooldown=0\ntick=60\n" });
  expect(tagRecord({ ...ok, ssid: "a=b" })).toEqual({ record: "v=1\nssid=a=b\nsec=open\ncooldown=0\ntick=60\n" });
});

test("an empty number field is not written as zero", () => {
  const ok = { ssid: "Shop", pass: "", sec: "open" as const, cooldown: 0, tick: 60 };
  expect(tagRecord({ ...ok, cooldown: Number.NaN })).toEqual({ error: "A rest of 0 to 3,600 seconds." });
  expect(tagRecord({ ...ok, tick: Number.NaN })).toEqual({ error: "A frame every 60 to 86,400 seconds, or 0 for none." });
});

test("with the floor off there are no controls", async () => {
  stub({ ...STATE, floorOn: false });
  render(<FloorPage />);
  expect(await screen.findByText(/switched off/i)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Wave at it" })).not.toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(screen.getByRole("log")).toBeInTheDocument();
});


test("an emptied number field is refused, not written as zero", async () => {
  stub();
  const user = userEvent.setup();
  render(<FloorPage />);
  await screen.findByText("boots 7");
  await user.type(screen.getByLabelText("Network name"), "Shop");
  await user.type(screen.getByLabelText("Passphrase"), "secret");
  await user.clear(screen.getByLabelText("A frame every (s)"));
  await user.click(screen.getByRole("button", { name: "Write the tag" }));
  expect(screen.getByText(/A frame every 60 to 86,400 seconds/)).toBeInTheDocument();
  expect(calls).toHaveLength(0);
});
