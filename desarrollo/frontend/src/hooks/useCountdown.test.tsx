import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { calculateCountdown, useCountdown } from "./useCountdown";

describe("useCountdown", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("counts down to the supplied deadline and stops at zero", () => {
    const start = new Date("2026-11-29T18:00:00-06:00");
    const deadline = new Date(start.getTime() + 65_000);
    vi.useFakeTimers();
    vi.setSystemTime(start);

    const { result } = renderHook(() => useCountdown(deadline));
    expect(result.current.formatted).toBe("00:01:05");

    act(() => {
      vi.advanceTimersByTime(5_000);
    });
    expect(result.current.formatted).toBe("00:01:00");

    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(result.current.totalSeconds).toBe(0);
    expect(result.current.closed).toBe(true);
  });

  it("treats a deadline at or before now as closed", () => {
    const now = new Date("2026-11-29T18:00:00-06:00");
    expect(calculateCountdown(now, now.getTime()).closed).toBe(true);
    expect(calculateCountdown(now.getTime() - 1, now.getTime()).formatted).toBe(
      "00:00:00",
    );
  });
});
