import { afterEach, describe, expect, test, vi } from "vitest";

import type { StagedSchemaChange } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { STAGED_WORK_RUNNING_LIMIT_MS } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { getStagedSchemaChangeQueryOptions } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

const STARTED_AT = "2026-12-15T10:00:00Z";

const CALCULATING: StagedSchemaChange = {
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
};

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
    vi.useFakeTimers({ now: Date.parse(STARTED_AT) + STAGED_WORK_RUNNING_LIMIT_MS - 1 });

    // WHEN
    const interval = getPollInterval(CALCULATING);

    // THEN
    expect(interval).toBe(STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS);
  });

  test("stops reading it once the calculation runs past the limit, as it did not finish", () => {
    // GIVEN
    vi.useFakeTimers({ now: Date.parse(STARTED_AT) + STAGED_WORK_RUNNING_LIMIT_MS });

    // WHEN
    const interval = getPollInterval(CALCULATING);

    // THEN
    expect(interval).toBe(false);
  });
});
