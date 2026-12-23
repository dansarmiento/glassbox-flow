import "@testing-library/jest-dom/vitest";

class MockResizeObserver implements ResizeObserver {
  observe(): void {
    // No-op in jsdom
  }
  unobserve(): void {
    // No-op in jsdom
  }
  disconnect(): void {
    // No-op in jsdom
  }
}

if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = MockResizeObserver;
}
