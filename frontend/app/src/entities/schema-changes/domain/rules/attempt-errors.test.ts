import { describe, expect, test } from "vitest";

import {
  getMigrationErrors,
  getUnrepeatedErrors,
} from "@/entities/schema-changes/domain/rules/attempt-errors";

import { generateSchemaChangeMigration } from "../../../../../tests/fake/schema-change";

const POOL_ERROR = "Pool LocationRack.slot_number has no free number left";

describe("getUnrepeatedErrors", () => {
  test("leaves out an error that a failed migration already shows", () => {
    const migrations = [generateSchemaChangeMigration({ status: "FAILED", errors: [POOL_ERROR] })];

    expect(getUnrepeatedErrors([POOL_ERROR], getMigrationErrors(migrations))).toEqual([]);
    expect(getUnrepeatedErrors([`${POOL_ERROR}\n`], getMigrationErrors(migrations))).toEqual([]);
  });

  test("keeps an error that says something else than the more specific places", () => {
    const merge = "Failed to merge branch 'add-location': the final check failed.";

    expect(getUnrepeatedErrors([merge], [POOL_ERROR, null])).toEqual([merge]);
  });

  test("shows an error repeated at the same place once", () => {
    expect(getUnrepeatedErrors([POOL_ERROR, null, POOL_ERROR], [])).toEqual([POOL_ERROR]);
  });
});
