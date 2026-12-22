import { afterEach, describe, expect, test, vi } from "vitest";

import type { StagedSchemaChange } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { getStagedSchemaChangeQueryOptions } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

const STARTED_AT = "2026-12-15T10:00:00Z";

const CALCULATING = {
  id: "staged-1",
  name: "locationsite_shortname_update",
  impact: {
    status: "RUNNING",
    calculated_at: STARTED_AT,
    out_of_date: false,
    schema_error: null,
    invalid_operations: [],
    steps: { items: [] },
  },
  applies: [],
} satisfies StagedSchemaChange;

function getPollInterval(staged: StagedSchemaChange) {
  const { refetchInterval } = getStagedSchemaChangeQueryOptions({ branchName: "branch-1" });
  if (typeof refetchInterval !== "function") throw new Error("The query polls with a function");
  const query = { state: { data: staged } } as Parameters<typeof refetchInterval>[0];
  return refetchInterval(query);
}

describe("getStagedSchemaChangeQueryOptions", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  test("reads the staged schema change again while its impact is calculated", () => {
    // GIVEN
    vi.useFakeTimers({ now: Date.parse(STARTED_AT) + 1000 });

    // WHEN
    const interval = getPollInterval(CALCULATING);

    // THEN
    expect(interval).toBe(STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS);
  });

  test("keeps polling while a worker has not started the calculation", () => {
    expect(
      getPollInterval({ ...CALCULATING, impact: { ...CALCULATING.impact, status: "WAITING" } })
    ).toBeGreaterThan(0);
  });

  test("stops polling when the calculation is done", () => {
    expect(
      getPollInterval({ ...CALCULATING, impact: { ...CALCULATING.impact, status: "DONE" } })
    ).toBe(false);
  });

  test("does not poll without an impact or an apply", () => {
    expect(getPollInterval({ ...CALCULATING, impact: null })).toBe(false);
  });

  test("keeps polling a long-running apply", () => {
    vi.useFakeTimers({ now: Date.parse(STARTED_AT) + 60 * 60 * 1000 });
    const interval = getPollInterval({
      ...CALCULATING,
      impact: null,
      applies: [{ status: "RUNNING", at: STARTED_AT, updated_at: STARTED_AT, error: null }],
    });
    expect(typeof interval).toBe("number");
  });

  test("keeps polling an hour-old calculation that is still running", () => {
    // GIVEN
    vi.useFakeTimers({ now: Date.parse(STARTED_AT) + 60 * 60 * 1000 });

    // WHEN
    const interval = getPollInterval(CALCULATING);

    // THEN
    expect(typeof interval).toBe("number");
    expect(Number(interval)).toBeGreaterThan(STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS);
  });
});
