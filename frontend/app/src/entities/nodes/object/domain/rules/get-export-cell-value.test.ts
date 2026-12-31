import { describe, expect, it } from "vitest";

import type { NodeCore, NodeFields, NodeObject } from "@/entities/nodes/object/domain/model/node";
import type { ExportColumn } from "@/entities/nodes/object/domain/model/object-export";

import { getExportCellValue } from "./get-export-cell-value";

const buildNode = (fields: NodeFields = {}): NodeObject => ({
  id: "node-1",
  hfid: ["ams1", "core1"],
  display_label: "ams1-core1",
  __typename: "InfraDevice",
  ...fields,
});

const buildPeer = (overrides: Partial<NodeCore> = {}): NodeCore => ({
  id: "peer-1",
  hfid: null,
  display_label: null,
  __typename: "LocationSite",
  ...overrides,
});

const attributeColumn = (name: string, attributeKind: string): ExportColumn => ({
  name,
  source: "attribute",
  attributeKind,
});

describe("getExportCellValue", () => {
  describe("core columns", () => {
    it("writes the node's ID in the id column", () => {
      // GIVEN
      const node = buildNode({ id: "18a2c3e0" });

      // WHEN
      const value = getExportCellValue(node, null, { name: "id", source: "core" });

      // THEN
      expect(value).toBe("18a2c3e0");
    });

    it("joins the HFID parts with two underscores", () => {
      // GIVEN
      const node = buildNode({ hfid: ["ams1", "core1"] });

      // WHEN
      const value = getExportCellValue(node, null, { name: "hfid", source: "core" });

      // THEN
      expect(value).toBe("ams1__core1");
    });

    it("writes an empty HFID cell when the node has no HFID", () => {
      // GIVEN
      const node = buildNode({ hfid: null });

      // WHEN
      const value = getExportCellValue(node, null, { name: "hfid", source: "core" });

      // THEN
      expect(value).toBe("");
    });

    it("writes the node's display label in the display_label column", () => {
      // GIVEN
      const node = buildNode({ display_label: "ams1 core 1" });

      // WHEN
      const value = getExportCellValue(node, null, { name: "display_label", source: "core" });

      // THEN
      expect(value).toBe("ams1 core 1");
    });

    it("writes the node's own kind from its type name in the kind column", () => {
      // GIVEN
      const node = buildNode({ __typename: "InfraDevice" });

      // WHEN
      const value = getExportCellValue(node, null, { name: "kind", source: "core" });

      // THEN
      expect(value).toBe("InfraDevice");
    });
  });

  describe("attribute columns", () => {
    it("writes a text value as it is stored", () => {
      // GIVEN
      const node = buildNode({ name: { value: "ams1-core1" } });

      // WHEN
      const value = getExportCellValue(node, null, attributeColumn("name", "Text"));

      // THEN
      expect(value).toBe("ams1-core1");
    });

    it("writes the stored choice of a dropdown, not its label", () => {
      // GIVEN
      const status = { value: "active", label: "Active", color: "#00ff00" };
      const node = buildNode({ status });

      // WHEN
      const value = getExportCellValue(node, null, attributeColumn("status", "Dropdown"));

      // THEN
      expect(value).toBe("active");
    });

    it("writes a date and time in UTC with seconds", () => {
      // GIVEN
      const node = buildNode({ installed_at: { value: "2026-11-30T15:05:00+01:00" } });

      // WHEN
      const value = getExportCellValue(node, null, attributeColumn("installed_at", "DateTime"));

      // THEN
      expect(value).toBe("2026-11-30T14:05:00Z");
    });

    it("writes a date and time that cannot be parsed unchanged", () => {
      // GIVEN
      const node = buildNode({ installed_at: { value: "next tuesday" } });

      // WHEN
      const value = getExportCellValue(node, null, attributeColumn("installed_at", "DateTime"));

      // THEN
      expect(value).toBe("next tuesday");
    });

    it.each([
      [true, "true"],
      [false, "false"],
    ])("writes the boolean %s as %s", (stored, expected) => {
      // GIVEN
      const node = buildNode({ enabled: { value: stored } });

      // WHEN
      const value = getExportCellValue(node, null, attributeColumn("enabled", "Boolean"));

      // THEN
      expect(value).toBe(expected);
    });

    it("writes the number 0 as 0, not as an empty cell", () => {
      // GIVEN
      const node = buildNode({ priority: { value: 0 } });

      // WHEN
      const value = getExportCellValue(node, null, attributeColumn("priority", "Number"));

      // THEN
      expect(value).toBe("0");
    });

    it.each([
      ["null", null],
      ["an empty string", ""],
    ])("writes %s as an empty cell", (_description, stored) => {
      // GIVEN
      const node = buildNode({ description: { value: stored } });

      // WHEN
      const value = getExportCellValue(node, null, attributeColumn("description", "Text"));

      // THEN
      expect(value).toBe("");
    });

    it("writes an empty cell when the node has no value for the attribute", () => {
      // GIVEN
      const node = buildNode();

      // WHEN
      const value = getExportCellValue(node, null, attributeColumn("description", "Text"));

      // THEN
      expect(value).toBe("");
    });
  });

  describe("cardinality-one relationship columns", () => {
    const siteColumn: ExportColumn = { name: "site", source: "relationship", cardinality: "one" };

    it("writes the peer's HFID parts joined with two underscores", () => {
      // GIVEN
      const peer = buildPeer({ hfid: ["ams1", "rack4"], display_label: "AMS1 rack 4" });
      const node = buildNode({ site: { node: peer } });

      // WHEN
      const value = getExportCellValue(node, null, siteColumn);

      // THEN
      expect(value).toBe("ams1__rack4");
    });

    it("writes the peer's display label when the peer has no HFID", () => {
      // GIVEN
      const peer = buildPeer({ hfid: null, display_label: "AMS1" });
      const node = buildNode({ site: { node: peer } });

      // WHEN
      const value = getExportCellValue(node, null, siteColumn);

      // THEN
      expect(value).toBe("AMS1");
    });

    it("writes the peer's ID when the peer has neither HFID nor display label", () => {
      // GIVEN
      const peer = buildPeer({ id: "18a2c3e1", hfid: [], display_label: "" });
      const node = buildNode({ site: { node: peer } });

      // WHEN
      const value = getExportCellValue(node, null, siteColumn);

      // THEN
      expect(value).toBe("18a2c3e1");
    });

    it("writes an empty cell when there is no peer", () => {
      // GIVEN
      const node = buildNode({ site: { node: null } });

      // WHEN
      const value = getExportCellValue(node, null, siteColumn);

      // THEN
      expect(value).toBe("");
    });
  });

  describe("cardinality-many relationship columns", () => {
    const tagsColumn: ExportColumn = { name: "tags", source: "relationship", cardinality: "many" };

    it("writes each peer as for one peer, joined by a comma and a space", () => {
      // GIVEN
      const node = buildNode({
        tags: {
          edges: [
            { node: buildPeer({ hfid: ["blue"] }) },
            { node: buildPeer({ display_label: "Red tag" }) },
            { node: buildPeer({ id: "18a2c3e2" }) },
          ],
        },
      });

      // WHEN
      const value = getExportCellValue(node, null, tagsColumn);

      // THEN
      expect(value).toBe("blue, Red tag, 18a2c3e2");
    });

    it("writes an empty cell when there are no peers", () => {
      // GIVEN
      const node = buildNode({ tags: { edges: [] } });

      // WHEN
      const value = getExportCellValue(node, null, tagsColumn);

      // THEN
      expect(value).toBe("");
    });
  });

  describe("metadata columns", () => {
    const metadata = {
      created_at: "2026-11-30T15:05:00+01:00",
      updated_at: "2026-12-01T09:30:15-05:00",
      created_by: { display_label: "Admin" },
      updated_by: null,
    };

    it.each([
      ["created_at", "2026-11-30T14:05:00Z"],
      ["updated_at", "2026-12-01T14:30:15Z"],
    ])("writes %s in UTC with seconds", (name, expected) => {
      // GIVEN
      const node = buildNode();

      // WHEN
      const value = getExportCellValue(node, metadata, { name, source: "metadata" });

      // THEN
      expect(value).toBe(expected);
    });

    it("writes the account that created the node as its display label", () => {
      // GIVEN
      const node = buildNode();

      // WHEN
      const value = getExportCellValue(node, metadata, { name: "created_by", source: "metadata" });

      // THEN
      expect(value).toBe("Admin");
    });

    it("writes an empty cell when the account is not known", () => {
      // GIVEN
      const node = buildNode();

      // WHEN
      const value = getExportCellValue(node, metadata, { name: "updated_by", source: "metadata" });

      // THEN
      expect(value).toBe("");
    });

    it("writes an empty cell when the node has no metadata", () => {
      // GIVEN
      const node = buildNode();

      // WHEN
      const value = getExportCellValue(node, null, { name: "created_at", source: "metadata" });

      // THEN
      expect(value).toBe("");
    });
  });
});
