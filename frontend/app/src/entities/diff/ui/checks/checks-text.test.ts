import { describe, expect, test } from "vitest";

import { generateArtifactCheck } from "../../../../../tests/fake/check";
import { bannerText, targetOf } from "./checks-text";

const IDLE = {
  hasValidators: true,
  checkCount: 8,
  failedByCategory: [],
  failedToRunCount: 0,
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

  test("counts the passed checks, not the validators, when nothing failed or runs", () => {
    // GIVEN
    const state = IDLE;

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({ tone: "passed", headline: "8 validator checks passed", details: "" });
  });

  test("tells a visitor who is not signed in why nothing can run", () => {
    // GIVEN
    const state = {
      ...IDLE,
      hasValidators: false,
      checkCount: 0,
      blocked: "Sign in to run checks",
    };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "none",
      headline: "No validators have run yet",
      details: "Sign in to run checks",
    });
  });

  test("says the requested checks are starting on a proposed change that has none yet", () => {
    // GIVEN
    const state = { ...IDLE, hasValidators: false, checkCount: 0, isStarting: true };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "running",
      headline: "No validators have run yet",
      details: "Starting the requested checks…",
    });
  });

  test("says a check failed to run, not that every check passed, when it recorded no failed check", () => {
    // GIVEN
    const state = { ...IDLE, failedToRunCount: 1 };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "failed",
      headline: "1 check failed to run",
      details: "Run all in its menu runs it again",
    });
  });
});

describe("targetOf", () => {
  test("removes only the artifact name, although the artifact and the target names contain the separator", () => {
    // GIVEN
    const check = generateArtifactCheck({ name: { value: "edge: startup: leaf-01: mgmt" } });

    // WHEN
    const target = targetOf(check, "edge: startup");

    // THEN
    expect(target).toBe("leaf-01: mgmt");
  });

  test("keeps the whole name when it does not start with the artifact name", () => {
    // GIVEN
    const check = generateArtifactCheck({ name: { value: "startup_config: leaf-01" } });

    // WHEN
    const targets = [targetOf(check, undefined), targetOf(check, "openconfig")];

    // THEN
    expect(targets).toEqual(["startup_config: leaf-01", "startup_config: leaf-01"]);
  });
});
