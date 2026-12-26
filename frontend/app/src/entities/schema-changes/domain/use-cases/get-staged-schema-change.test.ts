import { afterEach, describe, expect, test, vi } from "vitest";

import {
  getSchemaChangeFromApi,
  getSchemaChangeStepsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-from-api";
import {
  getStagedAppliesFromApi,
  getStagedSchemaChangeFromApi,
} from "@/entities/schema-changes/api/get-staged-schema-change-from-api";
import {
  getStagedApplies,
  getStagedState,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { getSchemaChange } from "@/entities/schema-changes/domain/use-cases/get-schema-change";
import { getStagedSchemaChange } from "@/entities/schema-changes/domain/use-cases/get-staged-schema-change";

import {
  generateDetailWire,
  generateImpactWire,
  generateSchemaChangeApiResult,
  generateStepWire,
} from "../../../../../tests/fake/schema-change";

vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");

const BRANCH = "branch-1";
const PAGE_SIZE = 10;
const APPLY_COUNT = 12;

function applyAt(index: number, status: "REFUSED" | "RUNNING") {
  return {
    application: {
      type: "APPLY" as const,
      status,
      at: `2026-12-15T10:${String(index).padStart(2, "0")}:00Z`,
      updated_at: `2026-12-15T10:${String(index).padStart(2, "0")}:30Z`,
      error: status === "REFUSED" ? `Refused ${index}` : null,
    },
  };
}

/** Eleven refused applies, oldest first, then the newest apply, which runs. */
const APPLIES = Array.from({ length: APPLY_COUNT }, (_, index) =>
  applyAt(index, index === APPLY_COUNT - 1 ? "RUNNING" : "REFUSED")
);

function stagedPage(offset: number, limit: number) {
  return {
    count: APPLY_COUNT,
    edges: APPLIES.slice(offset, offset + limit).map((node) => ({ node })),
  };
}

describe("reading the staged schema change of a branch", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("reads the applies after the first page, so its state is the one of its newest apply", async () => {
    // GIVEN
    vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
      data: {
        InfrahubSchemaChange: {
          edges: [
            {
              node: {
                id: "staged-1",
                name: "locationsite_shortname_update",
                impact: {
                  status: "DONE",
                  calculated_at: "2026-12-15T09:00:00Z",
                  out_of_date: false,
                  schema_error: null,
                  invalid_operations: [],
                  steps: { edges: [] },
                },
                steps: stagedPage(0, PAGE_SIZE),
              },
            },
          ],
        },
      },
    });
    vi.mocked(getStagedAppliesFromApi).mockImplementation(async ({ offset, limit }) => ({
      data: {
        InfrahubSchemaChange: {
          edges: [{ node: { id: "staged-1", steps: stagedPage(offset, limit) } }],
        },
      },
    }));

    // WHEN
    const staged = await getStagedSchemaChange({ branchName: BRANCH, stepsLimit: PAGE_SIZE });

    // THEN
    expect(staged?.applies).toHaveLength(APPLY_COUNT);
    expect(staged && getStagedState(staged)).toBe("APPLYING");
    expect(getStagedAppliesFromApi).toHaveBeenCalledTimes(1);
    expect(getStagedAppliesFromApi).toHaveBeenCalledWith({
      branchName: BRANCH,
      schemaChangeId: "staged-1",
      limit: PAGE_SIZE,
      offset: PAGE_SIZE,
    });
  });
});

describe("reading a staged schema change by its ID", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  const LIMITS = {
    stepMigrationsLimit: 10,
    failedApplyMigrationsLimit: 500,
    impactMigrationsLimit: 500,
    validationsLimit: 50,
    failingNodesLimit: 10,
  };

  function applyStep(index: number) {
    const { application } = applyAt(index, index === APPLY_COUNT - 1 ? "RUNNING" : "REFUSED");
    return generateStepWire({
      id: `apply-step-${index}`,
      status: "NOT_REACHED",
      application: {
        ...generateStepWire().application,
        id: `apply-${index}`,
        branch: BRANCH,
        ...application,
      },
    });
  }

  const STEPS = Array.from({ length: APPLY_COUNT }, (_, index) => ({ node: applyStep(index) }));

  test("reads the steps after the first page of a staged schema change", async () => {
    // GIVEN
    vi.mocked(getSchemaChangeFromApi).mockResolvedValue(
      generateSchemaChangeApiResult(
        generateDetailWire({
          id: "staged-1",
          status: "STAGED",
          version: null,
          branch: BRANCH,
          impact: generateImpactWire(),
          steps: { count: APPLY_COUNT, edges: STEPS.slice(0, PAGE_SIZE) },
        })
      )
    );
    vi.mocked(getSchemaChangeStepsFromApi).mockImplementation(
      async ({ stepsOffset, stepsLimit }) => ({
        data: {
          InfrahubSchemaChange: {
            edges: [
              {
                node: {
                  id: "staged-1",
                  steps: {
                    count: APPLY_COUNT,
                    edges: STEPS.slice(stepsOffset ?? 0, (stepsOffset ?? 0) + (stepsLimit ?? 0)),
                  },
                },
              },
            ],
          },
        },
      })
    );

    // WHEN
    const change = await getSchemaChange({
      branchName: BRANCH,
      schemaChangeId: "staged-1",
      stepsLimit: PAGE_SIZE,
      stepsPageSize: 50,
      ...LIMITS,
    });

    // THEN
    expect(change.steps.items.map(({ id }) => id)).toEqual(STEPS.map(({ node }) => node.id));
    expect(
      getStagedState({ impact: change.impact, applies: getStagedApplies(change.steps.items) })
    ).toBe("APPLYING");
    expect(getSchemaChangeStepsFromApi).toHaveBeenCalledWith(
      expect.objectContaining({
        schemaChangeId: "staged-1",
        stepsOffset: PAGE_SIZE,
        stepsLimit: 50,
      })
    );
  });

  test("reads every page of steps of an applied schema change", async () => {
    // GIVEN
    const steps = Array.from({ length: APPLY_COUNT }, (_, index) => ({
      node: generateStepWire({ id: `step-${index}` }),
    }));
    vi.mocked(getSchemaChangeFromApi).mockResolvedValue(
      generateSchemaChangeApiResult(
        generateDetailWire({
          id: "change-1",
          steps: { count: APPLY_COUNT, edges: steps.slice(0, PAGE_SIZE) },
        })
      )
    );
    vi.mocked(getSchemaChangeStepsFromApi).mockImplementation(
      async ({ stepsOffset, stepsLimit }) => ({
        data: {
          InfrahubSchemaChange: {
            edges: [
              {
                node: {
                  id: "change-1",
                  steps: {
                    count: APPLY_COUNT,
                    edges: steps.slice(stepsOffset ?? 0, (stepsOffset ?? 0) + (stepsLimit ?? 0)),
                  },
                },
              },
            ],
          },
        },
      })
    );

    // WHEN
    const change = await getSchemaChange({
      branchName: BRANCH,
      schemaChangeId: "change-1",
      stepsLimit: PAGE_SIZE,
      stepsPageSize: 50,
      ...LIMITS,
    });

    // THEN
    expect(change.steps.items.map(({ id }) => id)).toEqual(steps.map(({ node }) => node.id));
    expect(getSchemaChangeStepsFromApi).toHaveBeenCalledTimes(1);
  });
});
