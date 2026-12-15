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
    const [attempt, ...others] = attemptsOf(generateApplyRefusedWire());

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
    const [failed, refused] = attemptsOf(generateApplyFailedWire());

    expect(failed).toMatchObject({ id: "apply-step-2", status: "FAILED", failing_objects: null });
    expect(failed?.migrations.map(({ status, path }) => [status, path])).toEqual([
      ["FAILED", "schema/LocationRack/slot_number"],
      ["ROLLED_BACK", "schema/LocationSite/badge_policy"],
    ]);
    expect(refused).toMatchObject({ id: "apply-step-1", failing_objects: "NO_LONGER_STORED" });
  });

  test("a refused apply whose impact was calculated again no longer has its failing objects", () => {
    const wire = generateApplyRefusedWire();
    const [attempt] = attemptsOf({
      ...wire,
      impact: generateImpactWire({ calculated_at: "2026-12-15T15:00:00Z" }),
    });

    expect(attempt?.failing_objects).toBe("NO_LONGER_STORED");
  });

  test("leaves out the applies that changed the branch and the steps of other applications", () => {
    expect(attemptsOf(generateDetailWire())).toEqual([]);
    expect(
      attemptsOf(
        generateDetailWire({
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
        })
      )
    ).toEqual([]);
  });
});
