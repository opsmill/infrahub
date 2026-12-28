import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getDefaultQueryStaleTime, markServerDataAsChanging } from "./query-stale-time";

const MINUTE_MS = 60_000;

// Each test starts long after the changes that the tests before it marked.
let now = Date.now();

describe("getDefaultQueryStaleTime", () => {
  beforeEach(() => {
    now += 10 * MINUTE_MS;
    vi.useFakeTimers({ now });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("keeps data for 30 seconds while nothing changes", () => {
    // WHEN
    const staleTime = getDefaultQueryStaleTime();

    // THEN
    expect(staleTime).toBe(30_000);
  });

  it("keeps data for 2 seconds during the minute after a change, while tasks write its results", () => {
    // GIVEN
    markServerDataAsChanging();

    // WHEN
    vi.advanceTimersByTime(MINUTE_MS - 1);

    // THEN
    expect(getDefaultQueryStaleTime()).toBe(2000);
  });

  it("keeps data for 30 seconds again one minute after the last change", () => {
    // GIVEN
    markServerDataAsChanging();
    vi.advanceTimersByTime(MINUTE_MS / 2);
    markServerDataAsChanging();

    // WHEN
    vi.advanceTimersByTime(MINUTE_MS);

    // THEN
    expect(getDefaultQueryStaleTime()).toBe(30_000);
  });
});
