import "@testing-library/jest-dom/vitest";

// jsdom has no PointerEvent, so pointer events in tests would carry no coordinates.
if (typeof window.PointerEvent === "undefined") {
  class PointerEvent extends MouseEvent {
    readonly pointerId: number;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 0;
    }
  }
  window.PointerEvent = PointerEvent as unknown as typeof window.PointerEvent;
}
