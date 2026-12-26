import { expect, test, vi } from "vitest";

import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getBeforeMergeStepsFromApi } from "@/entities/schema-changes/api/get-before-merge-steps-from-api";
import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { countMergeOutcomes } from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import { countResultFailedValidations } from "@/entities/schema-changes/domain/rules/before-merge-result";

import {
  generateBeforeMergeMigrationWire,
  generateBeforeMergeResultApiResult,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepsApiResult,
  generateBeforeMergeStepWire,
  generateBeforeMergeValidationWire,
} from "../../../../../tests/fake/before-merge-result";
import {
  generateFinalValidationWire,
  generateMergeApplicationApiResult,
  generateMergeApplicationWire,
  generateMergeStepWire,
} from "../../../../../tests/fake/merge-application";
import { generateSchemaChangeMigration } from "../../../../../tests/fake/schema-change";
import { getBeforeMergeResult } from "./get-before-merge-result";
import { getMergeApplication } from "./get-merge-application";

vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-steps-from-api");
vi.mock("@/entities/schema-changes/api/get-merge-application-from-api");

const limits = {
  validationsLimit: 50,
  migrationsLimit: 500,
  stepsLimit: 50,
  failingNodesLimit: 10,
};

function page<T>(nodes: T[], offset: number, limit: number) {
  return {
    count: nodes.length,
    edges: nodes.slice(offset, offset + limit).map((node) => ({ node })),
  };
}

test.each(["BRANCH_ON_DEFAULT", "DEFAULT_ON_BRANCH"] as const)(
  "reads validation 51 and migration 501 for %s",
  async (direction) => {
    const validations = Array.from({ length: 51 }, (_, i) =>
      generateBeforeMergeValidationWire({
        id: String(i),
        result: i === 50 ? "FAILED" : "PASSED",
        causes: [{ position: 0 }],
      })
    );
    const migrations = Array.from({ length: 501 }, (_, i) =>
      generateBeforeMergeMigrationWire({
        id: String(i),
        causes: i === 500 ? [{ cause: "STATED", position: 1 }] : [],
      })
    );
    const step = (m = 0, v = 0) =>
      generateBeforeMergeStepWire({
        direction,
        validations: page(validations, v, 50),
        migrations: page(migrations, m, 500),
        status: "WOULD_FAIL",
      });
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(generateBeforeMergeResultWire({}, [step()]))
    );
    vi.mocked(getBeforeMergeStepsFromApi).mockImplementation(async (p) =>
      generateBeforeMergeStepsApiResult([step(p.migrationsOffset, p.validationsOffset)], 1)
    );
    const result = await getBeforeMergeResult({
      ...limits,
      branchName: "demo",
      dataValidationsLimit: 50,
    });
    if (!result) throw new Error("Missing check result");
    expect(countResultFailedValidations(result)).toBe(1);
    expect(result.steps.items[0]?.migrations.items).toHaveLength(501);
    if (direction === "BRANCH_ON_DEFAULT") {
      const groups = countMergeOutcomes(result.steps.items, () => 2).counts.filter(
        (group) => group.operationCount
      );
      expect(
        groups.map((group) => [group.outcome, group.operationCount, group.firstOperation?.position])
      ).toEqual([
        ["WOULD_FAIL", 1, 0],
        ["WOULD_CHANGE_DATA", 1, 1],
      ]);
    }
  }
);

test("includes late failed migrations and final validations in a rolled-back merge", async () => {
  const validations = Array.from({ length: 51 }, (_, i) =>
    generateFinalValidationWire({ id: String(i), result: i === 50 ? "FAILED" : "PASSED" })
  );
  const migrations = Array.from({ length: 501 }, (_, i) =>
    generateSchemaChangeMigration({ id: String(i), status: i === 500 ? "FAILED" : "APPLIED" })
  );
  vi.mocked(getMergeApplicationFromApi).mockImplementation(async (p) => {
    const step = generateMergeStepWire({
      migrations: page(migrations, p.migrationsOffset ?? 0, p.migrationsLimit),
    });
    return generateMergeApplicationApiResult(
      generateMergeApplicationWire({
        status: "ROLLED_BACK",
        final_validations: page(validations, p.validationsOffset ?? 0, p.validationsLimit),
        steps: page([step], p.stepsOffset, p.stepsLimit),
      })
    );
  });
  const result = await getMergeApplication({ ...limits, sourceBranch: "demo" });
  expect(result?.final_validations.items.at(-1)).toMatchObject({ id: "50", result: "FAILED" });
  expect(result?.steps.items[0]?.migrations.items.at(-1)).toMatchObject({
    id: "500",
    status: "FAILED",
  });
  expect(getMergeApplicationFromApi).toHaveBeenCalledTimes(3);
});
