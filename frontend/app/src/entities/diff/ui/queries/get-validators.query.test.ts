import { describe, expect, test } from "vitest";

import { getValidatorsQueryOptions, validatorsPollInterval } from "./get-validators.query";

describe("validatorsPollInterval", () => {
  test("polls every second just after a request, before any validator is queued", () => {
    // GIVEN
    const state = { sinceRequest: 2000, isRunning: false };

    // WHEN
    const interval = validatorsPollInterval(state);

    // THEN
    expect(interval).toBe(1000);
  });

  test("polls every 5 seconds just after a request once a validator runs", () => {
    // GIVEN
    const state = { sinceRequest: 2000, isRunning: true };

    // WHEN
    const interval = validatorsPollInterval(state);

    // THEN
    expect(interval).toBe(5000);
  });

  test("polls every 5 seconds later in the wait for the validators to start", () => {
    // GIVEN
    const state = { sinceRequest: 30_000, isRunning: false };

    // WHEN
    const interval = validatorsPollInterval(state);

    // THEN
    expect(interval).toBe(5000);
  });

  test("keeps polling every 5 seconds while a validator runs, long after the request", () => {
    // GIVEN
    const state = { sinceRequest: 600_000, isRunning: true };

    // WHEN
    const interval = validatorsPollInterval(state);

    // THEN
    expect(interval).toBe(5000);
  });

  test("stops polling when nothing runs and the wait is over", () => {
    // GIVEN
    const state = { sinceRequest: 600_000, isRunning: false };

    // WHEN
    const interval = validatorsPollInterval(state);

    // THEN
    expect(interval).toBe(false);
  });
});

describe("getValidatorsQueryOptions", () => {
  test("keeps the checks for 2 seconds only, also while nothing changes in this browser", () => {
    // WHEN
    const options = getValidatorsQueryOptions({ proposedChangeId: "pc-1" });

    // THEN
    expect(options.staleTime).toBe(2000);
  });
});
