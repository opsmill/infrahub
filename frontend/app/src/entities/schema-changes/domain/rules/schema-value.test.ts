import { describe, expect, test } from "vitest";

import {
  formatSchemaValue,
  getDefinitionProperties,
  getRenamedKind,
} from "@/entities/schema-changes/domain/rules/schema-value";

describe("formatSchemaValue", () => {
  test.each([
    ["no value", null, "-"],
    ["a string", "Site", "Site"],
    ["a number", 1000, "1000"],
    ["a boolean", false, "false"],
    ["an empty list", [], "-"],
    ["a list of strings", ["red", "blue"], "red, blue"],
    ["a list of named elements", [{ name: "shortname" }, { name: "city" }], "shortname, city"],
    ["an object", { min: 1 }, '{"min":1}'],
  ])("formats %s", (_, value, expected) => {
    // GIVEN
    const input = value;

    // WHEN
    const formatted = formatSchemaValue(input);

    // THEN
    expect(formatted).toBe(expected);
  });
});

describe("getDefinitionProperties", () => {
  test("dots nested properties and leaves out unset ones", () => {
    // GIVEN
    const definition = {
      name: "Site",
      namespace: "Location",
      description: null,
      attributes: [{ name: "shortname" }, { name: "city" }],
      display_label: { template: "{{ name }}" },
    };

    // WHEN
    const properties = getDefinitionProperties(definition);

    // THEN
    expect(properties).toEqual([
      { property: "name", value: "Site" },
      { property: "namespace", value: "Location" },
      { property: "attributes", value: "shortname, city" },
      { property: "display_label.template", value: "{{ name }}" },
    ]);
  });

  test("returns no row for an empty value", () => {
    // GIVEN
    const definition = null;

    // WHEN
    const properties = getDefinitionProperties(definition);

    // THEN
    expect(properties).toEqual([]);
  });
});

describe("getRenamedKind", () => {
  test("joins the namespace and the name", () => {
    // GIVEN
    const value = { name: "Building", namespace: "Location" };

    // WHEN
    const kind = getRenamedKind(value);

    // THEN
    expect(kind).toBe("LocationBuilding");
  });

  test("returns null when the value holds no name", () => {
    // GIVEN
    const value = { namespace: "Location" };

    // WHEN
    const kind = getRenamedKind(value);

    // THEN
    expect(kind).toBeNull();
  });
});
