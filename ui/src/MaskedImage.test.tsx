import { act, fireEvent, render, screen } from "@testing-library/react";
import { MaskedImage } from "./MaskedImage";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

test("a picture that fails to load asks for a fresh link, up to three times, two seconds apart", () => {
  const refresh = vi.fn();
  render(<MaskedImage src="http://x/a.jpg" alt="Shelf" onRefresh={refresh} />);
  const img = screen.getByRole("img", { name: "Shelf" });
  for (let i = 0; i < 4; i++) {
    fireEvent.error(img);
    act(() => vi.advanceTimersByTime(1999));
    expect(refresh).toHaveBeenCalledTimes(Math.min(i, 3));
    act(() => vi.advanceTimersByTime(1));
  }
  expect(refresh).toHaveBeenCalledTimes(3);
  expect(screen.getByText(/picture could not be loaded/i)).toBeInTheDocument();
});

test("a picture that loads resets the tries", () => {
  const refresh = vi.fn();
  render(<MaskedImage src="http://x/a.jpg" alt="Shelf" onRefresh={refresh} />);
  const img = screen.getByRole("img", { name: "Shelf" });
  fireEvent.error(img);
  act(() => vi.advanceTimersByTime(2000));
  fireEvent.load(img);
  expect(screen.queryByText(/could not be loaded/i)).not.toBeInTheDocument();
});
