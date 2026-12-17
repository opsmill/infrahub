import { describe, expect, test } from "vitest";

import { mapToSchemaChangeDetail } from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  StagedImpactState,
  StagedStateInput,
} from "@/entities/schema-changes/domain/model/staged-schema-change";
import {
  getApplySteps,
  getDataEffect,
  getSchemaChangeFailures,
  getStagedProgressMark,
  getStagedState,
  getStagedStateOf,
  isStagedWorkInProgress,
  STAGED_WORK_RUNNING_LIMIT_MS,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";

import {
  generateApplyRefusedWire,
  generateDetailWire,
} from "../../../../../tests/fake/schema-change";

const CALCULATED_AT = "2026-12-15T10:00:00Z";
const BEFORE = "2026-12-15T09:00:00Z";
const AFTER = "2026-12-15T11:00:00Z";

function impactWith(overrides: Partial<StagedImpactState> = {}): StagedImpactState {
  return {
    status: "DONE",
    calculated_at: CALCULATED_AT,
    out_of_date: false,
    schema_error: null,
    invalid_operations: [],
    steps: { items: [{ status: "PASSES" }] },
    ...overrides,
  };
}

describe("getStagedState", () => {
  test.each<[string, StagedStateInput, string]>([
    ["ready", { impact: impactWith(), applies: [] }, "READY"],
    [
      "would fail when a step of the impact would fail",
      { impact: impactWith({ steps: { items: [{ status: "WOULD_FAIL" }] } }), applies: [] },
      "WOULD_FAIL",
    ],
    [
      "out of date before would fail",
      {
        impact: impactWith({ out_of_date: true, steps: { items: [{ status: "WOULD_FAIL" }] } }),
        applies: [],
      },
      "OUT_OF_DATE",
    ],
    [
      "invalid when an operation no longer fits, even out of date",
      { impact: impactWith({ out_of_date: true, invalid_operations: [{}] }), applies: [] },
      "INVALID",
    ],
    [
      "invalid when the schema it produces is not valid",
      { impact: impactWith({ schema_error: "Duplicate attribute" }), applies: [] },
      "INVALID",
    ],
    ["calculating", { impact: impactWith({ status: "RUNNING" }), applies: [] }, "CALCULATING"],
    ["impact failed", { impact: impactWith({ status: "FAILED" }), applies: [] }, "IMPACT_FAILED"],
    ["not calculated without an impact", { impact: null, applies: [] }, "NOT_CALCULATED"],
    [
      "applying while its last apply runs",
      {
        impact: impactWith({ status: "RUNNING" }),
        applies: [{ status: "RUNNING", at: CALCULATED_AT, updated_at: CALCULATED_AT, error: null }],
      },
      "APPLYING",
    ],
    [
      "apply failed when its last apply failed after it calculated the impact again",
      {
        impact: impactWith(),
        applies: [
          { status: "ROLLED_BACK", at: BEFORE, updated_at: AFTER, error: "Pool exhausted" },
        ],
      },
      "APPLY_FAILED",
    ],
    [
      "the impact's state once the impact was calculated again after a failed apply",
      {
        impact: impactWith({ calculated_at: AFTER }),
        applies: [{ status: "FAILED", at: BEFORE, updated_at: BEFORE, error: "Pool exhausted" }],
      },
      "READY",
    ],
  ])("reads %s", (_, staged, expected) => {
    // GIVEN
    const input = staged;

    // WHEN
    const state = getStagedState(input);

    // THEN
    expect(state).toBe(expected);
  });
});

describe("isStagedWorkInProgress", () => {
  const START = Date.parse(CALCULATED_AT);
  const RUNNING_APPLY = {
    status: "RUNNING" as const,
    at: CALCULATED_AT,
    updated_at: CALCULATED_AT,
    error: null,
  };

  test.each<[string, StagedStateInput, number, boolean]>([
    [
      "a calculation of the impact within the limit",
      { impact: impactWith({ status: "RUNNING" }), applies: [] },
      START + STAGED_WORK_RUNNING_LIMIT_MS - 1,
      true,
    ],
    [
      "a calculation of the impact past the limit, which did not finish",
      { impact: impactWith({ status: "RUNNING" }), applies: [] },
      START + STAGED_WORK_RUNNING_LIMIT_MS,
      false,
    ],
    [
      "an apply within the limit",
      { impact: impactWith(), applies: [RUNNING_APPLY] },
      START + STAGED_WORK_RUNNING_LIMIT_MS - 1,
      true,
    ],
    [
      "an apply past the limit, which did not finish",
      { impact: impactWith(), applies: [RUNNING_APPLY] },
      START + STAGED_WORK_RUNNING_LIMIT_MS,
      false,
    ],
    ["no running work", { impact: impactWith(), applies: [] }, START, false],
  ])("%s", (_, staged, now, expected) => {
    // GIVEN
    const input = staged;

    // WHEN
    const isInProgress = isStagedWorkInProgress(input, now);

    // THEN
    expect(isInProgress).toBe(expected);
  });
});

describe("getDataEffect", () => {
  test("counts the deletions by unit, and of each kind the objects of the migration that changes the most", () => {
    // GIVEN
    const migrations = [
      {
        migration_name: "node.attribute.remove",
        kind_counts: [{ kind: "DcimDevice", node_count: 40, deleted_count: 38 }],
      },
      {
        migration_name: "attribute.optional.update",
        kind_counts: [
          { kind: "DcimDevice", node_count: 50, deleted_count: 0 },
          { kind: "LocationSite", node_count: 3, deleted_count: 0 },
        ],
      },
      {
        migration_name: "node.remove",
        kind_counts: [{ kind: "TestingLegacyAsset", node_count: 8, deleted_count: 8 }],
      },
      {
        migration_name: "node.relationship.remove",
        kind_counts: [{ kind: "LocationSite", node_count: 2, deleted_count: 5 }],
      },
      { migration_name: "attribute.kind.update", kind_counts: null },
    ];

    // WHEN
    const effect = getDataEffect(migrations);

    // THEN
    expect(effect).toEqual({ changedNodes: 53, deleted: { object: 8, value: 38, peer: 5 } });
  });
});

describe("the staged schema change read by its ID", () => {
  test("has the state of its last apply, refused after its impact, and an applied one has none", () => {
    // GIVEN
    const staged = mapToSchemaChangeDetail(generateApplyRefusedWire());
    const applied = mapToSchemaChangeDetail(generateDetailWire());

    // WHEN
    const states = [getStagedStateOf(staged), getStagedStateOf(applied)];

    // THEN
    expect(states).toEqual(["APPLY_FAILED", null]);
  });

  test("lists the steps of its applies", () => {
    // GIVEN
    const staged = mapToSchemaChangeDetail(generateApplyRefusedWire());

    // WHEN
    const steps = getApplySteps(staged);

    // THEN
    expect(steps.map(({ id }) => id)).toEqual(["apply-step-1"]);
  });

  test("marks the operations that its impact would make fail", () => {
    // GIVEN
    const staged = mapToSchemaChangeDetail(generateApplyRefusedWire());

    // WHEN
    const failures = getSchemaChangeFailures(staged);

    // THEN
    expect(failures.paths).toEqual(["schema/LocationSite/city/optional"]);
  });

  test("marks its progress with its state and the time of its impact", () => {
    // GIVEN
    const staged = mapToSchemaChangeDetail(generateApplyRefusedWire());

    // WHEN
    const mark = getStagedProgressMark(staged, "APPLY_FAILED");

    // THEN
    expect(mark).toBe("APPLY_FAILED 2026-12-15T14:18:51Z");
  });
});
