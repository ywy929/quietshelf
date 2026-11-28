import { render, screen } from "@testing-library/react";
import { Verdict } from "./Verdict";

const base = { key: "k", state: "partial", bare_pct: 52, confidence: 0.9, sentence: "About 52% of the shelf shows the wall.", processed_at: "2026-11-29T08:59:00Z" };

test("a verdict shows its state, how sure it is and why", () => {
  render(<Verdict verdict={base} />);
  expect(screen.getByText("Partly empty")).toBeInTheDocument();
  expect(screen.getByText("90% sure")).toBeInTheDocument();
  expect(screen.getByText(base.sentence)).toBeInTheDocument();
});

test("an error verdict is dimmed and says the picture is still current", () => {
  const { container } = render(<Verdict verdict={{ ...base, state: "error", bare_pct: null, confidence: 0 }} />);
  expect(container.firstChild).toHaveClass("dimmed");
  expect(screen.getByText("Could not judge")).toBeInTheDocument();
  expect(screen.getByText(/the picture is still current/i)).toBeInTheDocument();
});

test("no verdict yet is judging", () => {
  render(<Verdict verdict={null} />);
  expect(screen.getByText("Judging…")).toBeInTheDocument();
});
