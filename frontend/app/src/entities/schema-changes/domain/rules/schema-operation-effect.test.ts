import { describe, expect, test } from "vitest";

import type { SchemaChangeOperationWithMigrationCount } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getFailedValidationPaths,
  getOperationEffect,
  groupOperationsByEffect,
  isOperationOnPath,
} from "@/entities/schema-changes/domain/rules/schema-operation-effect";

import { generateSchemaChangeOperation } from "../../../../../tests/fake/schema-change";

function operationWith(
  overrides: Partial<SchemaChangeOperationWithMigrationCount> = {}
): SchemaChangeOperationWithMigrationCount {
  return {
    ...generateSchemaChangeOperation(),
    migration_count: 0,
    has_failed_migration: false,
    ...overrides,
  };
}

describe("getOperationEffect", () => {
  test.each([
    ["failed", operationWith({ migration_count: 2, has_failed_migration: true }), [], "FAILED"],
    [
      "failed when a validation on its attribute failed",
      operationWith(),
      ["schema/LocationSite/shortname/optional"],
      "FAILED",
    ],
    [
      "deleted data when a removal ran migrations",
      operationWith({ operation_type: "ELEMENT_REMOVE", migration_count: 1 }),
      [],
      "DELETED_DATA",
    ],
    [
      "changed data when another operation ran migrations",
      operationWith({ migration_count: 3 }),
      [],
      "CHANGED_DATA",
    ],
    [
      "no migration when a removal ran none",
      operationWith({ operation_type: "ELEMENT_REMOVE" }),
      [],
      "NO_MIGRATION",
    ],
  ])("reads %s", (_, operation, failedPaths, expected) => {
    // WHEN
    const effect = getOperationEffect(operation, failedPaths);

    // THEN
    expect(effect).toBe(expected);
  });
});

describe("isOperationOnPath", () => {
  test("matches a kind operation to any path on the kind", () => {
    // GIVEN
    const operation = generateSchemaChangeOperation({
      operation_type: "NODE_PROPERTY",
      section: null,
      element_name: null,
      property_name: "uniqueness_constraints",
    });

    // WHEN
    const isOnPath = isOperationOnPath(operation, "schema/LocationSite/uniqueness_constraints");

    // THEN
    expect(isOnPath).toBe(true);
  });

  test("does not match an attribute operation to a path on another attribute", () => {
    // GIVEN
    const operation = generateSchemaChangeOperation();

    // WHEN
    const isOnPath = isOperationOnPath(operation, "schema/LocationSite/name/unique");

    // THEN
    expect(isOnPath).toBe(false);
  });
});

describe("getFailedValidationPaths", () => {
  test("keeps the paths of the validations that failed or could not run", () => {
    // GIVEN
    const validation = {
      id: "validation-1",
      constraint_name: "attribute.optional.update",
      error: null,
      failing_nodes: { count: 0, items: [], hidden_count: 0, total: 0 },
    };

    // WHEN
    const paths = getFailedValidationPaths([
      { ...validation, path: "schema/A/x/optional", result: "PASSED" },
      { ...validation, path: "schema/B/y/optional", result: "FAILED" },
      { ...validation, path: "schema/C/z/optional", result: "ERROR" },
    ]);

    // THEN
    expect(paths).toEqual(["schema/B/y/optional", "schema/C/z/optional"]);
  });
});

describe("groupOperationsByEffect", () => {
  test("puts the failed operations first, then those that deleted or changed data, then the rest", () => {
    // GIVEN
    const none = operationWith({ position: 0 });
    const changed = operationWith({ position: 1, migration_count: 1 });
    const deleted = operationWith({
      position: 2,
      operation_type: "ELEMENT_REMOVE",
      migration_count: 1,
    });
    const failed = operationWith({ position: 3, migration_count: 1, has_failed_migration: true });

    // WHEN
    const groups = groupOperationsByEffect([none, changed, deleted, failed], []);

    // THEN
    expect(groups).toEqual([
      { effect: "FAILED", operations: [failed] },
      { effect: "DELETED_DATA", operations: [deleted] },
      { effect: "CHANGED_DATA", operations: [changed] },
      { effect: "NO_MIGRATION", operations: [none] },
    ]);
  });
});
