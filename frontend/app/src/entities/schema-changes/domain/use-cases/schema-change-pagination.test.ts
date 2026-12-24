import { expect, test, vi } from "vitest";

import {
  getSchemaChangeFromApi,
  getSchemaChangeImpactStepsFromApi,
  getSchemaChangeStepsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getStagedApplyProgressFromApi } from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import {
  getOperationEffect,
  NO_OPERATION_FAILURES,
} from "@/entities/schema-changes/domain/rules/schema-operation-effect";
import { getFailedImpactValidations } from "@/entities/schema-changes/domain/rules/staged-schema-change";

import {
  generateDetailWire,
  generateImpactStepWire,
  generateImpactWire,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSchemaChangeMigration,
  generateStepWire,
  generateValidationWire,
} from "../../../../../tests/fake/schema-change";
import { getSchemaChange } from "./get-schema-change";
import { getSchemaChangeOperations } from "./get-schema-change-operations";
import { getStagedApplyProgress } from "./get-staged-apply-progress";

vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-step-migrations-from-api");

const location = { branchName: "demo", schemaChangeId: "change-1" };

test("classifies an operation using the failure after 50 successful migrations", async () => {
  const page = (statuses: Array<"APPLIED" | "FAILED">) =>
    generateOperationsApiResult(location.schemaChangeId, [generateOperationWire({}, 51, statuses)]);
  vi.mocked(getSchemaChangeOperationsFromApi)
    .mockResolvedValueOnce(page(Array(50).fill("APPLIED")))
    .mockResolvedValueOnce(page(["FAILED"]));
  const result = await getSchemaChangeOperations({
    ...location,
    limit: 1,
    offset: 2,
    migrationStatusesLimit: 50,
  });
  expect(result.items[0]?.has_failed_migration).toBe(true);
  expect(getSchemaChangeOperationsFromApi).toHaveBeenLastCalledWith(
    expect.objectContaining({ offset: 2, migrationStatusesOffset: 50 })
  );
});

test("counts a failed staged validation beyond the first 50", async () => {
  const impactWith = (results: Array<"PASSED" | "FAILED">) =>
    generateImpactWire({
      steps: {
        count: 1,
        edges: [
          {
            node: generateImpactStepWire({
              validations: {
                count: 51,
                edges: results.map((result) => ({ node: generateValidationWire({ result }) })),
              },
            }),
          },
        ],
      },
    });
  const detail = (results: Array<"PASSED" | "FAILED">) =>
    generateSchemaChangeApiResult(generateDetailWire({ impact: impactWith(results) }));
  vi.mocked(getSchemaChangeFromApi).mockResolvedValueOnce(detail(Array(50).fill("PASSED")));
  vi.mocked(getSchemaChangeImpactStepsFromApi).mockResolvedValueOnce(detail(["FAILED"]));
  const change = await getSchemaChange({
    failedApplyMigrationsLimit: 500,
    ...location,
    validationsLimit: 50,
    stepsLimit: 10,
    stepsPageSize: 50,
  });
  expect(getFailedImpactValidations(change.impact!)).toHaveLength(1);
  expect(getSchemaChangeImpactStepsFromApi).toHaveBeenCalledWith(
    expect.objectContaining({ impactValidationsOffset: 50 })
  );
});

test("counts all 650 migrations of an apply with 500 statuses per page", async () => {
  vi.mocked(getStagedApplyProgressFromApi).mockImplementation(async ({ offset }) => ({
    data: {
      InfrahubSchemaChange: {
        edges: [
          {
            node: {
              id: location.schemaChangeId,
              steps: {
                edges: [
                  {
                    node: {
                      id: "step",
                      migrations: {
                        count: 650,
                        edges: Array.from({ length: offset ? 150 : 500 }, () => ({
                          node: { status: "APPLIED" as const },
                        })),
                      },
                    },
                  },
                ],
              },
            },
          },
        ],
      },
    },
  }));
  await expect(
    getStagedApplyProgress({ ...location, stepOffset: 0, stepId: "step", limit: 500 })
  ).resolves.toEqual({ done: 650, total: 650 });
  expect(getStagedApplyProgressFromApi).toHaveBeenCalledTimes(2);
});

test("keeps a past failure out of a recalculated staged forecast", async () => {
  vi.mocked(getSchemaChangeOperationsFromApi).mockResolvedValueOnce(
    generateOperationsApiResult(location.schemaChangeId, [
      generateOperationWire({}, 2, ["FAILED", "PLANNED"]),
    ])
  );
  const result = await getSchemaChangeOperations({
    ...location,
    limit: 1,
    offset: 0,
    migrationStatusesLimit: 50,
  });
  const operation = result.items[0]!;
  expect(operation.migration_count).toBe(2);
  expect(operation.planned_migration_counts).toHaveLength(1);
  expect(getOperationEffect(operation, NO_OPERATION_FAILURES, "PLANNED")).toBe("NO_DATA_CHANGE");
  expect(getOperationEffect(operation, NO_OPERATION_FAILURES)).toBe("FAILED");
});

test("reads a failed historical merge validation beyond the first page", async () => {
  const step = generateStepWire();
  function detail(result: "FAILED" | "PASSED") {
    const node = generateStepWire({
      application: {
        ...step.application,
        type: "MERGE",
        status: "ROLLED_BACK",
        final_validations: { count: 2, edges: [{ node: generateValidationWire({ result }) }] },
      },
    });
    return generateSchemaChangeApiResult(
      generateDetailWire({ steps: { count: 1, edges: [{ node }] } })
    );
  }
  vi.mocked(getSchemaChangeFromApi).mockResolvedValueOnce(detail("PASSED"));
  vi.mocked(getSchemaChangeStepsFromApi).mockResolvedValueOnce(detail("FAILED"));
  const change = await getSchemaChange({
    failedApplyMigrationsLimit: 500,
    ...location,
    stepsLimit: 1,
    stepsPageSize: 1,
    validationsLimit: 1,
  });
  expect(change.steps.items[0]?.application.final_validations.items.map((x) => x.result)).toEqual([
    "PASSED",
    "FAILED",
  ]);
  expect(getSchemaChangeStepsFromApi).toHaveBeenLastCalledWith(
    expect.objectContaining({ finalValidationsOffset: 1, stepsOffset: 0 })
  );
});

test("reads a failed migration beyond the first page of a staged apply attempt", async () => {
  const step = generateStepWire();
  function detail(status: "FAILED" | "ROLLED_BACK") {
    const node = generateStepWire({
      application: { ...step.application, type: "APPLY", status: "ROLLED_BACK" },
      migrations: { count: 2, edges: [{ node: generateSchemaChangeMigration({ status }) }] },
    });
    return generateSchemaChangeApiResult(
      generateDetailWire({ status: "STAGED", steps: { count: 1, edges: [{ node }] } })
    );
  }
  vi.mocked(getSchemaChangeFromApi).mockResolvedValueOnce(detail("ROLLED_BACK"));
  vi.mocked(getSchemaChangeStepsFromApi).mockResolvedValueOnce(detail("FAILED"));
  const change = await getSchemaChange({
    failedApplyMigrationsLimit: 500,
    ...location,
    stepsLimit: 1,
    stepsPageSize: 1,
    stepMigrationsLimit: 1,
  });
  expect(change.steps.items[0]?.migrations.items.map((x) => x.status)).toEqual([
    "ROLLED_BACK",
    "FAILED",
  ]);
  expect(getSchemaChangeStepsFromApi).toHaveBeenLastCalledWith(
    expect.objectContaining({ stepMigrationsOffset: 1, stepsOffset: 0, stepMigrationsLimit: 500 })
  );
});
