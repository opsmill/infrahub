import { describe, expect, test } from "vitest";

import type { SchemaChangeStep } from "@/entities/schema-changes/domain/model/schema-change";
import {
  countApplicationsByType,
  countStepMigrations,
  getDataBranches,
  getFailedStep,
  getRunningStep,
  hasFailingNodes,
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
      updated_at: "2026-12-01T10:00:00Z",
      error: null,
      final_validations: { count: 0, items: [] },
      ...application,
    },
  };
}

describe("getFailedStep", () => {
  test("gives the last step that has an error, with the error of the step or of its merge", () => {
    // GIVEN
    const merge = stepWith({ id: "step-2", application: { error: "merge error" } });
    const steps = [stepWith({ error: "first error" }), merge, stepWith({ id: "step-3" })];

    // WHEN
    const failed = getFailedStep(steps);

    // THEN
    expect(failed).toEqual({ step: merge, error: "merge error" });
  });

  test("gives nothing when no step has an error", () => {
    // GIVEN
    const steps = [stepWith()];

    // WHEN
    const failed = getFailedStep(steps);

    // THEN
    expect(failed).toBeNull();
  });
});

describe("getRunningStep", () => {
  test("gives the step that runs", () => {
    // GIVEN
    const running = stepWith({ id: "step-2", status: "RUNNING" });
    const steps = [stepWith(), running];

    // WHEN
    const step = getRunningStep(steps);

    // THEN
    expect(step).toBe(running);
  });
});

describe("hasFailingNodes", () => {
  const failingNodes = (total: number) => ({ count: 0, items: [], hidden_count: 0, total });
  const validation = (total: number) => ({
    id: "validation-1",
    constraint_name: "attribute.optional.update",
    path: "schema/LocationSite/shortname/optional",
    result: "FAILED" as const,
    error: null,
    failing_nodes: failingNodes(total),
    cause_positions: [],
  });

  test("finds a failing node in a validation of the merge that holds the step", () => {
    // GIVEN
    const step = stepWith({
      application: { final_validations: { count: 1, items: [validation(2)] } },
    });

    // WHEN
    const hasNodes = hasFailingNodes(step);

    // THEN
    expect(hasNodes).toBe(true);
  });

  test("finds none when the validations list no node", () => {
    // GIVEN
    const step = stepWith({ validations: { count: 1, items: [validation(0)] } });

    // WHEN
    const hasNodes = hasFailingNodes(step);

    // THEN
    expect(hasNodes).toBe(false);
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

describe("an application that did not change the schema", () => {
  test("is neither counted nor named as a branch whose data the schema change ran on", () => {
    // GIVEN
    const steps = [
      stepWith({ application: { branch: "branch-1" } }),
      stepWith({
        status: "NOT_REACHED",
        application: { branch: "main", type: "MERGE", status: "REFUSED" },
      }),
      stepWith({
        status: "ROLLED_BACK",
        application: { branch: "main", type: "MERGE", status: "ROLLED_BACK" },
      }),
      stepWith({
        status: "FAILED",
        application: { branch: "main", type: "MERGE", status: "FAILED" },
      }),
    ];

    // WHEN
    const branches = getDataBranches(steps);
    const counts = countApplicationsByType(steps);

    // THEN
    expect(branches).toEqual(["branch-1"]);
    expect(counts).toEqual([{ type: "LOAD", count: 1 }]);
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
