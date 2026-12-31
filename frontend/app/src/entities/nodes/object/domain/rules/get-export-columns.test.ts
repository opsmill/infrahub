import { describe, expect, it } from "vitest";

import {
  generateAttributeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { getExportColumns } from "./get-export-columns";

describe("getExportColumns", () => {
  it("starts with the id, hfid, display_label and kind columns", () => {
    // GIVEN
    const fields = [generateAttributeSchema({ name: "name", kind: "Text" })];

    // WHEN
    const columns = getExportColumns({ fields, includeMetadata: false });

    // THEN
    expect(columns.slice(0, 4)).toEqual([
      { name: "id", source: "core" },
      { name: "hfid", source: "core" },
      { name: "display_label", source: "core" },
      { name: "kind", source: "core" },
    ]);
  });

  it("follows the core columns with the visible fields in the order given", () => {
    // GIVEN
    const fields = [
      generateAttributeSchema({ name: "status", kind: "Dropdown" }),
      generateRelationshipSchema({ name: "site", cardinality: "one" }),
      generateAttributeSchema({ name: "name", kind: "Text" }),
      generateRelationshipSchema({ name: "tags", cardinality: "many" }),
    ];

    // WHEN
    const columns = getExportColumns({ fields, includeMetadata: false });

    // THEN
    expect(columns.slice(4).map((column) => column.name)).toEqual([
      "status",
      "site",
      "name",
      "tags",
    ]);
  });

  it.each(["Password", "HashedPassword", "JSON", "List", "Any"] as const)(
    "never exports an attribute of kind %s",
    (kind) => {
      // GIVEN
      const fields = [
        generateAttributeSchema({ name: "hidden_value", kind }),
        generateAttributeSchema({ name: "name", kind: "Text" }),
      ];

      // WHEN
      const columns = getExportColumns({ fields, includeMetadata: false });

      // THEN
      expect(columns.map((column) => column.name)).toEqual([
        "id",
        "hfid",
        "display_label",
        "kind",
        "name",
      ]);
    }
  );

  it("gives an attribute column its attribute kind", () => {
    // GIVEN
    const fields = [generateAttributeSchema({ name: "status", kind: "Dropdown" })];

    // WHEN
    const columns = getExportColumns({ fields, includeMetadata: false });

    // THEN
    expect(columns.slice(4)).toEqual([
      { name: "status", source: "attribute", attributeKind: "Dropdown" },
    ]);
  });

  it("gives a relationship column its cardinality", () => {
    // GIVEN
    const fields = [
      generateRelationshipSchema({ name: "site", cardinality: "one" }),
      generateRelationshipSchema({ name: "tags", cardinality: "many" }),
    ];

    // WHEN
    const columns = getExportColumns({ fields, includeMetadata: false });

    // THEN
    expect(columns.slice(4)).toEqual([
      { name: "site", source: "relationship", cardinality: "one" },
      { name: "tags", source: "relationship", cardinality: "many" },
    ]);
  });

  it("ends with the four metadata columns when metadata is included", () => {
    // GIVEN
    const fields = [generateAttributeSchema({ name: "name", kind: "Text" })];

    // WHEN
    const columns = getExportColumns({ fields, includeMetadata: true });

    // THEN
    expect(columns.slice(-4)).toEqual([
      { name: "created_at", source: "metadata" },
      { name: "updated_at", source: "metadata" },
      { name: "created_by", source: "metadata" },
      { name: "updated_by", source: "metadata" },
    ]);
  });

  it("adds no metadata column when metadata is not included", () => {
    // GIVEN
    const fields = [generateAttributeSchema({ name: "name", kind: "Text" })];

    // WHEN
    const columns = getExportColumns({ fields, includeMetadata: false });

    // THEN
    expect(columns.filter((column) => column.source === "metadata")).toEqual([]);
  });
});
