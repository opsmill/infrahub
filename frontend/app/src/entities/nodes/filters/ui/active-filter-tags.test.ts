import { describe, expect, it } from "vitest";

import type { UseFormatDateResult } from "@/shared/context/date-preferences-context";

import {
  formatAttributeFilterValue,
  getFilterTagDisplay,
} from "@/entities/nodes/filters/ui/active-filter-tags";
import {
  METADATA_OWNERS,
  METADATA_SOURCES,
} from "@/entities/nodes/object/domain/model/metadata-filter-definitions";
import { objectPermissionDecisions } from "@/entities/role-manager/domain/model/decision";

import {
  generateAttributeSchema,
  generateRelationshipSchema,
} from "../../../../../tests/fake/schema";

// Stub the preference-aware formatter; these tests assert labels/conditions, not date formatting.
const formatDate: UseFormatDateResult["formatDate"] = (date) => new Date(date).toISOString();

const syncStatusSchema = generateAttributeSchema({
  name: "sync_status",
  label: "Sync status",
  kind: "Dropdown",
  choices: [
    { name: "in-sync", label: "In Sync" },
    { name: "error-import", label: "Import Error" },
  ],
});

describe("formatAttributeFilterValue", () => {
  it("returns string representation for boolean kind", () => {
    // GIVEN
    const schema = generateAttributeSchema({ kind: "Boolean" });
    const value = true;

    // WHEN
    const result = formatAttributeFilterValue({ schema, value, formatDate });

    // THEN
    expect(result).toBe("true");
  });

  it("returns the value as-is for text kind", () => {
    // GIVEN
    const schema = generateAttributeSchema({ kind: "Text" });
    const value = "hello";

    // WHEN
    const result = formatAttributeFilterValue({ schema, value, formatDate });

    // THEN
    expect(result).toBe("hello");
  });

  it("formats the value as a date for datetime kind", () => {
    // GIVEN
    const schema = generateAttributeSchema({ kind: "DateTime" });
    const value = "2024-01-15T10:30:00Z";

    // WHEN
    const result = formatAttributeFilterValue({ schema, value, formatDate });

    // THEN
    expect(result).toBe("2024-01-15T10:30:00.000Z");
  });

  it("returns the choice label of a dropdown value", () => {
    // GIVEN
    const value = "error-import";

    // WHEN
    const result = formatAttributeFilterValue({ schema: syncStatusSchema, value, formatDate });

    // THEN
    expect(result).toBe("Import Error");
  });

  it("keeps the stored dropdown value when it matches no choice", () => {
    // GIVEN
    const value = "error-ref-missing";

    // WHEN
    const result = formatAttributeFilterValue({ schema: syncStatusSchema, value, formatDate });

    // THEN
    expect(result).toBe("error-ref-missing");
  });

  it("keeps the stored value of a text attribute with an enum", () => {
    // GIVEN
    const schema = generateAttributeSchema({ kind: "Text", enum: ["OPEN", "MERGED"] });

    // WHEN
    const result = formatAttributeFilterValue({ schema, value: "OPEN", formatDate });

    // THEN
    expect(result).toBe("OPEN");
  });
});

describe("getFilterTagDisplay", () => {
  it("returns label and value for attribute value filter", () => {
    // GIVEN
    const filter = { name: "hostname__value", value: "server01" };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "hostname", label: "Hostname", kind: "Text" }),
      },
    });

    // THEN
    expect(result).toEqual({
      label: "Hostname",
      condition: "contains",
      value: "server01",
    });
  });

  it("shows the dropdown choice label in the tag", () => {
    // GIVEN
    const filter = { name: "sync_status__value", value: "error-import" };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: { type: "attribute", schema: syncStatusSchema },
    });

    // THEN
    expect(result).toEqual({
      label: "Sync status",
      condition: "contains",
      value: "Import Error",
    });
  });

  it("reads 'is' for a filter that the request matches on the whole value", () => {
    // GIVEN
    const filter = { name: "sync_status__value", value: "error-import" };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: { type: "attribute", schema: syncStatusSchema, isExactMatch: true },
    });

    // THEN
    expect(result).toEqual({ label: "Sync status", condition: "is", value: "Import Error" });
  });

  it("returns null for value filter on a relationship definition", () => {
    // GIVEN
    const filter = { name: "site__value", value: "test" };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "relationship",
        schema: generateRelationshipSchema({ name: "site" }),
      },
    });

    // THEN
    expect(result).toBeNull();
  });

  it("returns display labels for relationship ids filter", () => {
    // GIVEN
    const filter = {
      name: "site__ids",
      value: [
        { id: "1", display_label: "Site A" },
        { id: "2", display_label: "Site B" },
      ],
    };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "relationship",
        schema: generateRelationshipSchema({ name: "site", label: "Site" }),
      },
    });

    // THEN
    expect(result).toEqual({
      label: "Site",
      condition: "is any of",
      value: "Site A, Site B",
    });
  });

  it("returns display labels for metadata-user ids filter", () => {
    // GIVEN
    const filter = {
      name: "node_metadata__created_by__ids",
      value: [
        { id: "1", display_label: "Admin" },
        { id: "2", display_label: "User" },
      ],
    };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "metadata-user",
        name: "node_metadata__created_by",
        label: "Created by",
        peer: "CoreAccount",
      },
    });

    // THEN
    expect(result).toEqual({
      label: "Created by",
      condition: "is any of",
      value: "Admin, User",
    });
  });

  it("returns null for ids filter on attribute definition", () => {
    // GIVEN
    const filter = { name: "name__ids", value: ["a"] };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "name" }),
      },
    });

    // THEN
    expect(result).toBeNull();
  });

  it("returns is empty condition for isnull filter with true value", () => {
    // GIVEN
    const filter = { name: "description__isnull", value: true };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "description", label: "Description" }),
      },
    });

    // THEN
    expect(result).toEqual({
      label: "Description",
      condition: "is empty",
      value: "",
    });
  });

  it("returns is not empty condition for isnull filter with false value", () => {
    // GIVEN
    const filter = { name: "description__isnull", value: false };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "description", label: "Description" }),
      },
    });

    // THEN
    expect(result).toEqual({
      label: "Description",
      condition: "is not empty",
      value: "",
    });
  });

  it("returns null for unknown field key", () => {
    // GIVEN
    const filter = { name: "name__unknown", value: "test" };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "name" }),
      },
    });

    // THEN
    expect(result).toBeNull();
  });

  it("returns the decision label for a decision filter definition", () => {
    // GIVEN
    const filter = { name: "decision__value", value: 2 };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "permission-decision",
        schema: generateAttributeSchema({ name: "decision", label: "Decision", kind: "Number" }),
        options: objectPermissionDecisions,
      },
    });

    // THEN
    expect(result).toEqual({
      label: "Decision",
      condition: "is",
      value: "Allow on default branch",
    });
  });

  it("falls back to the raw value when the decision value is not in the options", () => {
    // GIVEN
    const filter = { name: "decision__value", value: 99 };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "permission-decision",
        schema: generateAttributeSchema({ name: "decision", label: "Decision", kind: "Number" }),
        options: objectPermissionDecisions,
      },
    });

    // THEN
    expect(result).toEqual({
      label: "Decision",
      condition: "is",
      value: 99,
    });
  });

  it("returns before/after display for metadata-date filters", () => {
    // GIVEN
    const filter = { name: "node_metadata__created_at__after", value: "2024-01-15T10:30:00.000Z" };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "metadata-date",
        name: "node_metadata__created_at",
        label: "Created at",
      },
    });

    // THEN
    expect(result).not.toBeNull();
    expect(result!.label).toBe("Created at");
    expect(result!.condition).toBe("after");
  });

  it.each([
    { name: "hostname__owner__id", condition: "owner is" },
    { name: "hostname__source__id", condition: "source is" },
  ])("names the node of $name after '$condition'", ({ name, condition }) => {
    // GIVEN
    const filter = { name, value: { id: "group-1", display_label: "Network team" } };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "hostname", label: "Hostname", kind: "Text" }),
        hasLineageMetadataFilters: true,
      },
    });

    // THEN
    expect(result).toEqual({ label: "Hostname", condition, value: "Network team" });
  });

  it("shows the id of the owner of an attribute when the filter has no label for it", () => {
    // GIVEN
    const filter = { name: "hostname__owner__id", value: { id: "group-1" } };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "hostname", label: "Hostname", kind: "Text" }),
        hasLineageMetadataFilters: true,
      },
    });

    // THEN
    expect(result).toEqual({ label: "Hostname", condition: "owner is", value: "group-1" });
  });

  it.each([
    {
      case: "a column of a table that has no kind",
      filterDefinition: {
        type: "attribute" as const,
        schema: generateAttributeSchema({ name: "hostname", label: "Hostname", kind: "Text" }),
      },
    },
    {
      case: "a relationship",
      filterDefinition: {
        type: "relationship" as const,
        schema: generateRelationshipSchema({ name: "hostname", label: "Hostname" }),
      },
    },
  ])(
    "returns null for an owner filter on $case, which has no such filter",
    ({ filterDefinition }) => {
      // GIVEN
      const filter = {
        name: "hostname__owner__id",
        value: { id: "group-1", display_label: "Network team" },
      };

      // WHEN
      const result = getFilterTagDisplay({ formatDate, filter, filterDefinition });

      // THEN
      expect(result).toBeNull();
    }
  );

  it("returns null for an owner filter whose value is not a node", () => {
    // GIVEN
    const filter = { name: "hostname__owner__id", value: "group-1" };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "hostname", label: "Hostname", kind: "Text" }),
        hasLineageMetadataFilters: true,
      },
    });

    // THEN
    expect(result).toBeNull();
  });

  it("reads the value filter of an attribute named owner as a value filter", () => {
    // GIVEN
    const filter = { name: "owner__value", value: "network" };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "owner", label: "Owner", kind: "Text" }),
      },
    });

    // THEN
    expect(result).toEqual({ label: "Owner", condition: "contains", value: "network" });
  });

  it.each([
    { definition: METADATA_OWNERS, label: "Owners" },
    { definition: METADATA_SOURCES, label: "Sources" },
  ])("names the node of the $label filter after 'is'", ({ definition, label }) => {
    // GIVEN
    const filter = {
      name: `${definition.name}__ids`,
      value: [{ id: "group-1", display_label: "Network team" }],
    };

    // WHEN
    const result = getFilterTagDisplay({ formatDate, filter, filterDefinition: definition });

    // THEN
    expect(result).toEqual({ label, condition: "is", value: "Network team" });
  });

  it("returns null for an owners filter whose value is not a list", () => {
    // GIVEN
    const filter = { name: "node_metadata__owners__ids", value: "group-1" };

    // WHEN
    const result = getFilterTagDisplay({ formatDate, filter, filterDefinition: METADATA_OWNERS });

    // THEN
    expect(result).toBeNull();
  });

  it("returns null for a filter whose name has no operator", () => {
    // GIVEN
    const filter = { name: "hostname", value: "server01" };

    // WHEN
    const result = getFilterTagDisplay({
      formatDate,
      filter,
      filterDefinition: {
        type: "attribute",
        schema: generateAttributeSchema({ name: "hostname", label: "Hostname", kind: "Text" }),
      },
    });

    // THEN
    expect(result).toBeNull();
  });
});
