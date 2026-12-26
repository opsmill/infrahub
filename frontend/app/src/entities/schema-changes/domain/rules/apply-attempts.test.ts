import { describe, expect, test } from "vitest";

import { mapToSchemaChangeDetail } from "@/entities/schema-changes/api/schema-change.mappers";
import { getApplyAttempts } from "@/entities/schema-changes/domain/rules/apply-attempts";

import {
  generateApplyFailedWire,
  generateApplyRefusedWire,
  generateDetailWire,
  generateImpactWire,
  generateStepWire,
} from "../../../../../tests/fake/schema-change";

const attemptsOf = (wire: ReturnType<typeof generateDetailWire>) => {
  const change = mapToSchemaChangeDetail(wire);
  return getApplyAttempts(change.steps.items, change.impact);
};

describe("getApplyAttempts", () => {
  test("a refused apply keeps its failing objects in the impact that refused it", () => {
    // GIVEN
    const wire = generateApplyRefusedWire();

    // WHEN
    const [attempt, ...others] = attemptsOf(wire);

    // THEN
    expect(others).toHaveLength(0);
    expect(attempt).toMatchObject({
      id: "apply-step-1",
      status: "REFUSED",
      failing_objects: "CURRENT_IMPACT",
      migrations: [],
    });
    expect(attempt?.error).toContain("failed for 3 objects");
  });

  test("lists the newest apply first, with the migrations that it did not apply", () => {
    // GIVEN
    const wire = generateApplyFailedWire();

    // WHEN
    const [failed, refused] = attemptsOf(wire);

    // THEN
    expect(failed).toMatchObject({ id: "apply-step-2", status: "FAILED", failing_objects: null });
    expect(failed?.migrations.map(({ status, path }) => [status, path])).toEqual([
      ["FAILED", "schema/LocationRack/slot_number"],
      ["ROLLED_BACK", "schema/LocationSite/badge_policy"],
    ]);
    expect(refused).toMatchObject({ id: "apply-step-1", failing_objects: "NO_LONGER_STORED" });
  });

  test("a refused apply whose impact was calculated again no longer has its failing objects", () => {
    // GIVEN
    const wire = {
      ...generateApplyRefusedWire(),
      impact: generateImpactWire({ calculated_at: "2026-12-15T15:00:00Z" }),
    };

    // WHEN
    const [attempt] = attemptsOf(wire);

    // THEN
    expect(attempt?.failing_objects).toBe("NO_LONGER_STORED");
  });

  test("leaves out the applies that changed the branch and the steps of other applications", () => {
    // GIVEN
    const loaded = generateDetailWire();
    const applied = generateDetailWire({
      steps: {
        count: 1,
        edges: [
          {
            node: generateStepWire({
              application: {
                ...generateStepWire().application,
                type: "APPLY",
                status: "APPLIED",
              },
            }),
          },
        ],
      },
    });

    // WHEN
    const attempts = [attemptsOf(loaded), attemptsOf(applied)];

    // THEN
    expect(attempts).toEqual([[], []]);
  });
});
