import { describe, expect, test } from "vitest";

import type { SchemaChangeStep } from "@/entities/schema-changes/domain/model/schema-change";
import {
  countApplicationsByType,
  countStepMigrations,
  getDataBranches,
  getSchemaChangeError,
} from "@/entities/schema-changes/domain/rules/schema-change-summary";

function stepWith(
  overrides: Partial<Omit<SchemaChangeStep, "application">> & {
    application?: Partial<SchemaChangeStep["application"]>;
  } = {}
): SchemaChangeStep {
  const { application, ...step } = overrides;
  return {
    id: "step-1",
    direction: "DIRECT",
    status: "APPLIED",
    at: "2026-12-01T10:00:00Z",
    error: null,
    left_out_operations: [],
    migrations: { count: 0, items: [] },
    validations: { count: 0, items: [] },
    ...step,
    application: {
      id: "application-1",
      type: "LOAD",
      status: "APPLIED",
      branch: "branch-1",
      source_branch: null,
      at: "2026-12-01T10:00:00Z",
      error: null,
      final_validations: { count: 0, items: [] },
      ...application,
    },
  };
}

describe("getSchemaChangeError", () => {
  test("gives the error of the last step that has one", () => {
    // GIVEN
    const steps = [
      stepWith({ error: "first error" }),
      stepWith({ application: { error: "merge error" } }),
      stepWith(),
    ];

    // WHEN
    const error = getSchemaChangeError(steps);

    // THEN
    expect(error).toBe("merge error");
  });
});

describe("getDataBranches", () => {
  test("names each branch whose data a step ran on once, without the steps that did not run", () => {
    // GIVEN
    const steps = [
      stepWith({ application: { branch: "branch-1" } }),
      stepWith({ application: { branch: "main", type: "MERGE" } }),
      stepWith({ application: { branch: "branch-1" } }),
      stepWith({ status: "NOT_REACHED", application: { branch: "branch-2" } }),
    ];

    // WHEN
    const branches = getDataBranches(steps);

    // THEN
    expect(branches).toEqual(["branch-1", "main"]);
  });
});

describe("countApplicationsByType", () => {
  test("counts the loads, merges and rebases of the steps", () => {
    // GIVEN
    const steps = [
      stepWith(),
      stepWith({ application: { type: "REBASE" } }),
      stepWith({ application: { type: "REBASE" } }),
    ];

    // WHEN
    const counts = countApplicationsByType(steps);

    // THEN
    expect(counts).toEqual([
      { type: "LOAD", count: 1 },
      { type: "REBASE", count: 2 },
    ]);
  });
});

describe("countStepMigrations", () => {
  test("adds up the migrations of every step", () => {
    // GIVEN
    const steps = [
      stepWith({ migrations: { count: 3, items: [] } }),
      stepWith({ migrations: { count: 2, items: [] } }),
    ];

    // WHEN
    const count = countStepMigrations({ count: 2, items: steps });

    // THEN
    expect(count).toBe(5);
  });

  test("gives no total when the page holds only some of the steps", () => {
    // GIVEN
    const steps = [stepWith({ migrations: { count: 3, items: [] } })];

    // WHEN
    const count = countStepMigrations({ count: 2, items: steps });

    // THEN
    expect(count).toBeNull();
  });
});
