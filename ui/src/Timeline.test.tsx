import { render, screen, within } from "@testing-library/react";
import { Timeline } from "./Timeline";
import type { TimelineEvent } from "./api";

const at = (h: number, m: number) => new Date(2026, 10, 29, h, m).getTime() / 1000;

test("the timeline shows changes and verdicts, and leaves out quiet readings", () => {
  const events: TimelineEvent[] = [
    { kind: "verdict", at: at(9, 2), state: "empty", bare_pct: 100, confidence: 0.9, key: "k3" },
    { kind: "reading", at: at(9, 1), trigger: "motion", changed: true, flip: true, occluded: false, regions: 90, battery_pct: 90 },
    { kind: "reading", at: at(8, 30), trigger: "timer", changed: false, flip: false, occluded: false, regions: 0, battery_pct: 90 },
    { kind: "reading", at: at(8, 10), trigger: "motion", changed: false, flip: false, occluded: true, regions: 140, battery_pct: 90 },
    { kind: "reading", at: at(8, 0), trigger: "motion", changed: false, flip: true, occluded: false, regions: 0, battery_pct: 90 },
  ];
  render(<Timeline events={events} />);
  const rows = screen.getAllByRole("listitem").map((li) => li.textContent);
  expect(rows).toEqual([
    "09:02Judged empty · 100% bare",
    "09:01The shelf changed",
    "08:10Something in front of the lens",
    "08:00Back as it was stocked",
  ]);
});

test("an empty timeline says so", () => {
  render(<Timeline events={[]} />);
  expect(within(screen.getByRole("region", { name: "Today" })).getByText(/nothing has happened/i)).toBeInTheDocument();
});

test("a verdict is listed only when the state changes, and the list stops at twelve rows", () => {
  const v = (m: number, state: string): TimelineEvent => ({ kind: "verdict", at: at(9, m), state, bare_pct: state === "stocked" ? 11 : 52, confidence: 0.9, key: `k${m}` });
  const events = [v(9, "stocked"), v(8, "partial"), v(7, "partial"), v(6, "stocked"), v(5, "stocked"), v(4, "stocked")];
  render(<Timeline events={events} />);
  expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "09:09Judged stocked · 11% bare",
    "09:07Judged partly empty · 52% bare",
    "09:04Judged stocked · 11% bare",
  ]);
});

test("a long day is cut to the twelve latest rows", () => {
  const events: TimelineEvent[] = Array.from({ length: 30 }, (_, i) => ({ kind: "verdict", at: at(9, 59 - i), state: i % 2 ? "stocked" : "partial", bare_pct: 11, confidence: 0.9, key: `k${i}` }));
  render(<Timeline events={events} />);
  expect(screen.getAllByRole("listitem")).toHaveLength(12);
  expect(screen.getByText(/and 18 earlier/)).toBeInTheDocument();
});
