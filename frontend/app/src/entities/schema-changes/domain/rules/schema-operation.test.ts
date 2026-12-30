import { describe, expect, test } from "vitest";

import type {
  InvalidOperation,
  JsonValue,
  SchemaChangeOperation,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  getAddedElementSummary,
  getInvalidOperationReason,
  getOperationChange,
  getOperationDiff,
  getOperationPath,
  getOperationTitle,
} from "@/entities/schema-changes/domain/rules/schema-operation";

import { generateSchemaChangeOperation } from "../../../../../tests/fake/schema-change";

describe("getOperationTitle", () => {
  test.each([
    [
      "an attribute made mandatory",
      generateSchemaChangeOperation({ property_name: "optional", value: false }),
      "Make shortname of LocationSite mandatory",
    ],
    [
      "an attribute made optional",
      generateSchemaChangeOperation({ property_name: "optional", value: true }),
      "Make shortname of LocationSite optional",
    ],
    [
      "an attribute made unique",
      generateSchemaChangeOperation({ property_name: "unique", value: true }),
      "Make shortname of LocationSite unique",
    ],
    [
      "an attribute made not unique",
      generateSchemaChangeOperation({ property_name: "unique", value: false }),
      "Make shortname of LocationSite not unique",
    ],
    [
      "a renamed relationship",
      generateSchemaChangeOperation({
        section: "RELATIONSHIPS",
        element_name: "devices",
        property_name: "name",
        previous_value: "devices",
        value: "equipment",
      }),
      "Rename the relationship devices of LocationSite to equipment",
    ],
    [
      "another element property",
      generateSchemaChangeOperation({ property_name: "label", value: "Short name" }),
      "Change label of LocationSite.shortname",
    ],
    [
      "an added attribute",
      generateSchemaChangeOperation({
        operation_type: "ELEMENT_ADD",
        property_name: null,
        value: { name: "shortname" },
      }),
      "Add the attribute shortname to LocationSite",
    ],
    [
      "a removed relationship",
      generateSchemaChangeOperation({
        operation_type: "ELEMENT_REMOVE",
        section: "RELATIONSHIPS",
        element_name: "devices",
        property_name: null,
      }),
      "Remove the relationship devices from LocationSite",
    ],
    [
      "an added node",
      generateSchemaChangeOperation({
        operation_type: "NODE_ADD",
        node_type: "NODE",
        section: null,
        element_name: null,
        property_name: null,
      }),
      "Add the kind LocationSite",
    ],
    [
      "an added generic",
      generateSchemaChangeOperation({
        operation_type: "NODE_ADD",
        kind: "LocationGeneric",
        node_type: "GENERIC",
        section: null,
        element_name: null,
        property_name: null,
      }),
      "Add the generic LocationGeneric",
    ],
    [
      "a removed kind",
      generateSchemaChangeOperation({
        operation_type: "NODE_REMOVE",
        section: null,
        element_name: null,
        property_name: null,
      }),
      "Remove the kind LocationSite",
    ],
    [
      "a renamed kind",
      generateSchemaChangeOperation({
        operation_type: "NODE_RENAME",
        section: null,
        element_name: null,
        property_name: null,
        value: { name: "Building", namespace: "Location" },
      }),
      "Rename the kind LocationSite to LocationBuilding",
    ],
    [
      "a kind property",
      generateSchemaChangeOperation({
        operation_type: "NODE_PROPERTY",
        section: null,
        element_name: null,
        property_name: "description",
      }),
      "Change description of LocationSite",
    ],
  ])("describes %s", (_, operation, expected) => {
    // GIVEN
    const input = operation;

    // WHEN
    const title = getOperationTitle(input);

    // THEN
    expect(title).toBe(expected);
  });
});

describe("getOperationPath", () => {
  test("names the kind and the element for an element operation", () => {
    // GIVEN
    const operation = generateSchemaChangeOperation();

    // WHEN
    const path = getOperationPath(operation);

    // THEN
    expect(path).toBe("LocationSite.shortname");
  });

  test("names the kind alone for a kind operation", () => {
    // GIVEN
    const operation = generateSchemaChangeOperation({
      operation_type: "NODE_PROPERTY",
      section: null,
      element_name: null,
    });

    // WHEN
    const path = getOperationPath(operation);

    // THEN
    expect(path).toBe("LocationSite");
  });
});

describe("getOperationChange", () => {
  test.each([
    [
      "a property change",
      generateSchemaChangeOperation({ previous_value: true, value: false }),
      { type: "updated", property: "optional", before: "true", after: "false" },
    ],
    [
      "a property set from no value",
      generateSchemaChangeOperation({
        property_name: "description",
        previous_value: null,
        value: "Sites",
      }),
      { type: "updated", property: "description", before: "-", after: "Sites" },
    ],
    [
      "a kind rename",
      generateSchemaChangeOperation({
        operation_type: "NODE_RENAME",
        section: null,
        element_name: null,
        property_name: null,
        value: { name: "Building", namespace: "Location" },
      }),
      { type: "updated", property: "kind", before: "LocationSite", after: "LocationBuilding" },
    ],
    [
      "an addition",
      generateSchemaChangeOperation({ operation_type: "ELEMENT_ADD", value: { name: "x" } }),
      { type: "added" },
    ],
    [
      "a removal",
      generateSchemaChangeOperation({ operation_type: "NODE_REMOVE", value: null }),
      { type: "removed" },
    ],
  ])("describes %s", (_, operation, expected) => {
    // GIVEN
    const input = operation;

    // WHEN
    const change = getOperationChange(input);

    // THEN
    expect(change).toEqual(expected);
  });
});

describe("getAddedElementSummary", () => {
  test.each([
    [
      "the kind of an added optional attribute",
      generateSchemaChangeOperation({
        operation_type: "ELEMENT_ADD",
        property_name: null,
        value: { name: "commit_rate", kind: "Number", optional: true },
      }),
      "Number, optional",
    ],
    [
      "the kind of an added mandatory attribute",
      generateSchemaChangeOperation({
        operation_type: "ELEMENT_ADD",
        property_name: null,
        value: { name: "serial", kind: "Text", optional: false },
      }),
      "Text",
    ],
    [
      "the peer and cardinality of an added relationship",
      generateSchemaChangeOperation({
        operation_type: "ELEMENT_ADD",
        section: "RELATIONSHIPS",
        property_name: null,
        value: { name: "site", peer: "LocationSite", cardinality: "one" },
      }),
      "LocationSite, one",
    ],
    ["nothing for a property change", generateSchemaChangeOperation(), null],
  ])("gives %s", (_, operation, expected) => {
    // GIVEN
    const input = operation;

    // WHEN
    const summary = getAddedElementSummary(input);

    // THEN
    expect(summary).toBe(expected);
  });
});

describe("getOperationDiff", () => {
  test("splits an added definition into one row per property", () => {
    // GIVEN
    const operation = generateSchemaChangeOperation({
      operation_type: "ELEMENT_ADD",
      property_name: null,
      previous_value: null,
      value: {
        name: "shortname",
        kind: "Text",
        optional: false,
        description: null,
        parameters: { regex: "^[a-z]+$" },
      },
    });

    // WHEN
    const diff = getOperationDiff(operation);

    // THEN
    expect(diff).toEqual({
      status: "ADDED",
      rows: [
        { property: "name", before: "-", after: "shortname" },
        { property: "kind", before: "-", after: "Text" },
        { property: "optional", before: "-", after: "false" },
        { property: "parameters.regex", before: "-", after: "^[a-z]+$" },
      ],
    });
  });

  test("lists no property row for a removal whose values are empty", () => {
    // GIVEN
    const operation = generateSchemaChangeOperation({
      operation_type: "ELEMENT_REMOVE",
      property_name: null,
      previous_value: null,
      value: null,
    });

    // WHEN
    const diff = getOperationDiff(operation);

    // THEN
    expect(diff).toEqual({ status: "REMOVED", rows: [] });
  });

  test("shows one row with the value before and after for a property change", () => {
    // GIVEN
    const operation = generateSchemaChangeOperation({ previous_value: true, value: false });

    // WHEN
    const diff = getOperationDiff(operation);

    // THEN
    expect(diff).toEqual({
      status: "UPDATED",
      rows: [{ property: "optional", before: "true", after: "false" }],
    });
  });
});

interface InvalidOperationCase {
  reason: InvalidOperation["reason"];
  operation: SchemaChangeOperation;
  currentValue: JsonValue;
  expected: string;
}

describe("getInvalidOperationReason", () => {
  test.each<InvalidOperationCase>([
    {
      reason: "ELEMENT_REMOVED",
      operation: generateSchemaChangeOperation({ section: "RELATIONSHIPS" }),
      currentValue: null,
      expected: "the relationship was removed from the branch",
    },
    {
      reason: "ELEMENT_EXISTS",
      operation: generateSchemaChangeOperation({
        operation_type: "ELEMENT_ADD",
        property_name: null,
      }),
      currentValue: { name: "shortname", kind: "Text" },
      expected: "the attribute already exists on the branch",
    },
    {
      reason: "ELEMENT_EXISTS",
      operation: generateSchemaChangeOperation({
        operation_type: "NODE_RENAME",
        element_name: null,
        section: null,
      }),
      currentValue: { name: "Site", namespace: "Location" },
      expected: "the kind already exists on the branch",
    },
    {
      reason: "VALUE_CHANGED",
      operation: generateSchemaChangeOperation(),
      currentValue: "S/N",
      expected: "the value changed on the branch to S/N",
    },
  ])(
    "says why an operation no longer fits: $expected",
    ({ reason, operation, currentValue, expected }) => {
      // GIVEN
      const invalid = { position: operation.position, reason, current_value: currentValue };

      // WHEN
      const text = getInvalidOperationReason(operation, invalid);

      // THEN
      expect(text).toBe(expected);
    }
  );
});
