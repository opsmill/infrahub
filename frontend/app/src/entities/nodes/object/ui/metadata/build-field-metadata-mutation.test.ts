import { describe, expect, it } from "vitest";

import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { buildFieldMetadataMutation } from "@/entities/nodes/object/ui/metadata/build-field-metadata-mutation";

import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNodeWithMetadata,
} from "../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";

describe("buildFieldMetadataMutation", () => {
  const objectData: NodeObjectWithMetadata = {
    id: "device-1",
    display_label: "atl1-edge1",
    __typename: "InfraDevice",
    name: generateNodeAttributeWithMetadata({ value: "atl1-edge1" }),
    site: generateRelationshipNodeWithMetadata({
      node: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
    }),
  };
  const nameSchema = generateAttributeSchema({ name: "name" });
  const siteSchema = generateRelationshipSchema({ name: "site", cardinality: "one" });

  it("changes the metadata of an attribute without changing its value", () => {
    // GIVEN
    const formValues = { owner: { id: "owner-1" }, source: { id: "source-1" } };

    // WHEN
    const data = buildFieldMetadataMutation({ objectData, fieldSchema: nameSchema, formValues });

    // THEN
    expect(data).toStrictEqual({
      id: "device-1",
      name: { owner: "owner-1", source: "source-1" },
    });
  });

  it("changes the owners and sources of a relationship without changing its peer", () => {
    // GIVEN
    const formValues = { owner: { id: "owner-1" }, source: { id: "source-1" } };

    // WHEN
    const data = buildFieldMetadataMutation({ objectData, fieldSchema: siteSchema, formValues });

    // THEN
    expect(data).toStrictEqual({
      id: "device-1",
      site: { owners: [{ id: "owner-1" }], sources: [{ id: "source-1" }] },
    });
  });

  it("makes a relationship inherit its owners and removes its sources when the form clears them", () => {
    // GIVEN
    const formValues = { owner: null, source: null };

    // WHEN
    const data = buildFieldMetadataMutation({ objectData, fieldSchema: siteSchema, formValues });

    // THEN
    expect(data).toStrictEqual({ id: "device-1", site: { owners: null, sources: [] } });
  });

  it("sends a cleared value, and leaves out a value that the form does not have", () => {
    // GIVEN
    const formValues = { owner: null, source: undefined };

    // WHEN
    const data = buildFieldMetadataMutation({ objectData, fieldSchema: nameSchema, formValues });

    // THEN
    expect(data).toStrictEqual({ id: "device-1", name: { owner: null } });
  });
});
