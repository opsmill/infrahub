import { describe, expect, test } from "vitest";

import {
  getLoadedSchemaChanges,
  getMigrationPath,
  getSchemaChangeTitle,
  getSchemaChangeVersionLabel,
  groupMigrationsByName,
} from "@/entities/schema-changes/domain/rules/schema-change-history";

import {
  generateSchemaChangeMigration,
  generateSchemaChangeOperation,
} from "../../../../../tests/fake/schema-change";

describe("getSchemaChangeTitle", () => {
  test("names the first operation and how many more there are", () => {
    // GIVEN
    const change = {
      summary: "locationsite_shortname_update_and_2_more",
      operation_count: 3,
      first_operation: generateSchemaChangeOperation(),
    };

    // WHEN
    const title = getSchemaChangeTitle(change);

    // THEN
    expect(title).toBe("Make shortname of LocationSite mandatory, and 2 more operations");
  });

  test("names the operation alone when there is one", () => {
    // GIVEN
    const change = {
      summary: "locationsite_shortname_update",
      operation_count: 1,
      first_operation: generateSchemaChangeOperation(),
    };

    // WHEN
    const title = getSchemaChangeTitle(change);

    // THEN
    expect(title).toBe("Make shortname of LocationSite mandatory");
  });

  test("falls back to the summary when there is no operation", () => {
    // GIVEN
    const change = { summary: "core_schema_update", operation_count: 0, first_operation: null };

    // WHEN
    const title = getSchemaChangeTitle(change);

    // THEN
    expect(title).toBe("core_schema_update");
  });
});

describe("getSchemaChangeVersionLabel", () => {
  test("shows the version of an applied schema change on five digits, as its name does", () => {
    // GIVEN
    const change = { version: 12, status: "APPLIED" as const };

    // WHEN
    const label = getSchemaChangeVersionLabel(change);

    // THEN
    expect(label).toBe("00012");
  });

  test("shows the status of a schema change without a version", () => {
    // GIVEN
    const change = { version: null, status: "FAILED" as const };

    // WHEN
    const label = getSchemaChangeVersionLabel(change);

    // THEN
    expect(label).toBe("failed");
  });
});

describe("groupMigrationsByName", () => {
  test("groups migrations by type in the order each type first appears", () => {
    // GIVEN
    const a = generateSchemaChangeMigration({ id: "a", migration_name: "node.attribute.add" });
    const b = generateSchemaChangeMigration({ id: "b", migration_name: "attribute.kind.update" });
    const c = generateSchemaChangeMigration({ id: "c", migration_name: "node.attribute.add" });

    // WHEN
    const groups = groupMigrationsByName([
      { migration: a, cause: "STATED" },
      { migration: b },
      { migration: c, cause: "DERIVED" },
    ]);

    // THEN
    expect(groups).toEqual([
      {
        migrationName: "node.attribute.add",
        items: [
          { migration: a, cause: "STATED" },
          { migration: c, cause: "DERIVED" },
        ],
      },
      { migrationName: "attribute.kind.update", items: [{ migration: b }] },
    ]);
  });
});

describe("getMigrationPath", () => {
  test("joins the kind, the field and the property that are set", () => {
    // GIVEN
    const migration = { schema_kind: "DcimDevice", field_name: "serial", property_name: null };

    // WHEN
    const path = getMigrationPath(migration);

    // THEN
    expect(path).toBe("DcimDevice.serial");
  });
});

describe("getLoadedSchemaChanges", () => {
  test("lists the schema changes of every page once, in the order of the pages", () => {
    // GIVEN
    const pages = [
      { items: [{ id: "change-3" }, { id: "change-2" }] },
      // A schema change created between the two reads moved change-2 to the next page.
      { items: [{ id: "change-2" }, { id: "change-1" }] },
    ];

    // WHEN
    const changes = getLoadedSchemaChanges(pages);

    // THEN
    expect(changes.map(({ id }) => id)).toEqual(["change-3", "change-2", "change-1"]);
  });

  test("lists the staged schema change first, once, wherever its creation date puts it", () => {
    // GIVEN
    const pages = [
      { items: [{ id: "change-3" }, { id: "staged" }], staged: { id: "staged" } },
      { items: [{ id: "change-1" }] },
    ];

    // WHEN
    const changes = getLoadedSchemaChanges(pages);

    // THEN
    expect(changes.map(({ id }) => id)).toEqual(["staged", "change-3", "change-1"]);
  });
});
