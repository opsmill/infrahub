import { describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import {
  getRootSchemaOfHierarchicalSchema,
  isHierarchicalSchema,
} from "@/entities/schema/domain/rules/is-hierarchical-schema";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { generateNodeSchema } from "../../../../../tests/fake/schema";

describe("isHierarchicalSchema", () => {
  it("should return true when schema has a hierarchy", () => {
    // GIVEN
    const schema = generateNodeSchema({ hierarchy: "test-hierarchy" });

    // WHEN
    const result = isHierarchicalSchema(schema);

    // THEN
    expect(result).toBe(true);
  });

  it("should return false when schema has no hierarchy", () => {
    // GIVEN
    const schema = generateNodeSchema({ hierarchy: null });

    // WHEN
    const result = isHierarchicalSchema(schema);

    // THEN
    expect(result).toBe(false);
  });
});

describe("getRootSchemaOfHierarchicalSchema", () => {
  it("should return the root schema when found in direct parent hierarchy", () => {
    // GIVEN
    const rootSchema = generateNodeSchema({ kind: "Root" });
    const childSchema = generateNodeSchema({ kind: "Child", parent: "Root" });
    vi.spyOn(store, "get").mockReturnValue([rootSchema, childSchema]);

    // WHEN
    const result = getRootSchemaOfHierarchicalSchema(childSchema);

    // THEN
    expect(result).toBe(rootSchema);
    expect(store.get).toHaveBeenCalledWith(nodeSchemasAtom);
  });

  it("should return the root schema when found through multiple levels", () => {
    // GIVEN
    const rootSchema = generateNodeSchema({ kind: "Root" });
    const parentSchema = generateNodeSchema({ kind: "Parent", parent: "Root" });
    const childSchema = generateNodeSchema({ kind: "Child", parent: "Parent" });
    vi.spyOn(store, "get").mockReturnValue([rootSchema, parentSchema, childSchema]);

    // WHEN
    const result = getRootSchemaOfHierarchicalSchema(childSchema);

    // THEN
    expect(result).toBe(rootSchema);
    expect(store.get).toHaveBeenCalledWith(nodeSchemasAtom);
  });

  it("should return the original schema when no parent exists", () => {
    // GIVEN
    const schema = generateNodeSchema({ kind: "Orphan", parent: "NonExistent" });
    vi.spyOn(store, "get").mockReturnValue([schema]);

    // WHEN
    const result = getRootSchemaOfHierarchicalSchema(schema);

    // THEN
    expect(result).toBe(schema);
    expect(store.get).toHaveBeenCalledWith(nodeSchemasAtom);
  });

  it("should return the schema itself when its parent is its own kind", () => {
    // GIVEN
    const schema = generateNodeSchema({ kind: "Region", parent: "Region" });
    vi.spyOn(store, "get").mockReturnValue([schema]);

    // WHEN
    const result = getRootSchemaOfHierarchicalSchema(schema);

    // THEN
    expect(result).toBe(schema);
  });

  it("should return the ancestor whose parent is its own kind", () => {
    // GIVEN
    const regionSchema = generateNodeSchema({ kind: "Region", parent: "Region" });
    const siteSchema = generateNodeSchema({ kind: "Site", parent: "Region" });
    vi.spyOn(store, "get").mockReturnValue([regionSchema, siteSchema]);

    // WHEN
    const result = getRootSchemaOfHierarchicalSchema(siteSchema);

    // THEN
    expect(result).toBe(regionSchema);
  });

  it("should return the last kind before a repeated one when the parents form a loop", () => {
    // GIVEN
    const roomSchema = generateNodeSchema({ kind: "Room", parent: "Rack" });
    const rackSchema = generateNodeSchema({ kind: "Rack", parent: "Floor" });
    const floorSchema = generateNodeSchema({ kind: "Floor", parent: "Room" });
    vi.spyOn(store, "get").mockReturnValue([roomSchema, rackSchema, floorSchema]);

    // WHEN
    const result = getRootSchemaOfHierarchicalSchema(roomSchema);

    // THEN
    expect(result).toBe(floorSchema);
  });

  it("should return the schema itself when it has no parent", () => {
    // GIVEN
    const schema = generateNodeSchema({ kind: "Root", parent: null });
    vi.spyOn(store, "get").mockReturnValue([schema]);

    // WHEN
    const result = getRootSchemaOfHierarchicalSchema(schema);

    // THEN
    expect(result).toBe(schema);
    expect(store.get).toHaveBeenCalledWith(nodeSchemasAtom);
  });
});
