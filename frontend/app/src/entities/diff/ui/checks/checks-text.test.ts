import { describe, expect, test } from "vitest";

import { bannerText } from "./checks-text";

const IDLE = {
  checkCount: 8,
  failedByCategory: [],
  retryingCount: 0,
  waitingCount: 0,
  isStarting: false,
  isRunning: false,
};

describe("bannerText", () => {
  test("names the failed checks by category, then what is starting", () => {
    // GIVEN
    const state = {
      ...IDLE,
      failedByCategory: [
        { label: "Artifacts", count: 4 },
        { label: "Generators", count: 1 },
      ],
      isStarting: true,
    };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "failed",
      headline: "5 checks failed",
      details: "Artifacts: 4, Generators: 1 · Starting the requested checks…",
    });
  });

  test("says the checks are running when a retry fixed every failure but has not finished", () => {
    // GIVEN
    const state = { ...IDLE, retryingCount: 3, isRunning: true };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "running",
      headline: "Checks are running",
      details: "Retrying 3 checks…",
    });
  });

  test("says every check passed when nothing failed or runs", () => {
    // WHEN
    const banner = bannerText(IDLE);

    // THEN
    expect(banner).toEqual({ tone: "passed", headline: "All 8 checks passed", details: "" });
  });

  test("tells a visitor who is not signed in why nothing can run", () => {
    // GIVEN
    const state = { ...IDLE, checkCount: 0, blocked: "Sign in to run checks" };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "none",
      headline: "No checks have run yet",
      details: "Sign in to run checks",
    });
  });
});
