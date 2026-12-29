import { describe, expect, test } from "vitest";

import {
  getMigrationErrors,
  getUnrepeatedErrors,
} from "@/entities/schema-changes/domain/rules/attempt-errors";

import { generateSchemaChangeMigration } from "../../../../../tests/fake/schema-change";

const POOL_ERROR = "Pool LocationRack.slot_number has no free number left";

describe("getUnrepeatedErrors", () => {
  test("leaves out an error that a failed migration already shows", () => {
    // GIVEN
    const migrations = [generateSchemaChangeMigration({ status: "FAILED", errors: [POOL_ERROR] })];

    // WHEN
    const results = [
      getUnrepeatedErrors([POOL_ERROR], getMigrationErrors(migrations)),
      getUnrepeatedErrors([`${POOL_ERROR}\n`], getMigrationErrors(migrations)),
    ];

    // THEN
    expect(results).toEqual([[], []]);
  });

  test("keeps an error that says something else than the more specific places", () => {
    // GIVEN
    const merge = "Failed to merge branch 'add-location': the final check failed.";

    // WHEN
    const errors = getUnrepeatedErrors([merge], [POOL_ERROR, null]);

    // THEN
    expect(errors).toEqual([merge]);
  });

  test("shows an error repeated at the same place once", () => {
    // GIVEN
    const repeated = [POOL_ERROR, null, POOL_ERROR];

    // WHEN
    const errors = getUnrepeatedErrors(repeated, []);

    // THEN
    expect(errors).toEqual([POOL_ERROR]);
  });
});
