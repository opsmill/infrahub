import { describe, expect, test } from "vitest";

import { VALIDATION_CONCLUSIONS, VALIDATION_STATES } from "@/entities/diff/domain/model/check";
import { CHECKS_LABEL } from "@/entities/diff/ui/checks/checks-labels";

import { getValidatorsStats } from "./checks";

function createValidator(state: string, conclusion: string | null = null) {
  return { state: { value: state }, conclusion: { value: conclusion } };
}

describe("getValidatorsStats", () => {
  test.each<[string, string | null, string]>([
    [VALIDATION_STATES.QUEUED, null, CHECKS_LABEL.QUEUED],
    [VALIDATION_STATES.IN_PROGRESS, null, CHECKS_LABEL.IN_PROGRESS],
    [VALIDATION_STATES.COMPLETED, VALIDATION_CONCLUSIONS.UNKNOWN, CHECKS_LABEL.UNKNOWN],
    [VALIDATION_STATES.COMPLETED, VALIDATION_CONCLUSIONS.SUCCESS, CHECKS_LABEL.SUCCESS],
    [VALIDATION_STATES.COMPLETED, VALIDATION_CONCLUSIONS.FAILURE, CHECKS_LABEL.FAILURE],
  ])("counts validators with state %s and conclusion %s as %s", (state, conclusion, label) => {
    // GIVEN
    const validators = [createValidator(state, conclusion), createValidator(state, conclusion)];

    // WHEN
    const statistics = getValidatorsStats(validators);

    // THEN
    expect(statistics).toEqual([expect.objectContaining({ name: label, value: 2 })]);
  });

  test("counts queued and unknown validators together", () => {
    // GIVEN
    const validators = [
      createValidator(VALIDATION_STATES.QUEUED),
      createValidator(VALIDATION_STATES.QUEUED),
      createValidator(VALIDATION_STATES.COMPLETED, VALIDATION_CONCLUSIONS.UNKNOWN),
    ];

    // WHEN
    const statistics = getValidatorsStats(validators);

    // THEN
    expect(statistics).toEqual([
      expect.objectContaining({ name: CHECKS_LABEL.QUEUED, value: 2 }),
      expect.objectContaining({ name: CHECKS_LABEL.UNKNOWN, value: 1 }),
    ]);
  });

  test("reports empty when there are no validators", () => {
    // GIVEN
    const validators: ReturnType<typeof createValidator>[] = [];

    // WHEN
    const statistics = getValidatorsStats(validators);

    // THEN
    expect(statistics).toEqual([{ name: CHECKS_LABEL.EMPTY, value: 1 }]);
  });
});
