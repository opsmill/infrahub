import { beforeEach, describe, expect, it } from "vitest";

import type { ProfileData } from "@/shared/components/form/object-form";
import { getAttributeDefaultValue } from "@/shared/components/form/utils/getAttributeDefaultValue";
import { store } from "@/shared/stores";

import type { NodeObject, NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import {
  genericSchemasAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

import { generateNodeAttributeWithMetadata } from "../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateGenericSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateTemplateSchema,
} from "../../../../../tests/fake/schema";

describe("getAttributeDefaultValue", () => {
  beforeEach(() => {
    // Initialize schema store with necessary schemas for type checking
    const nodeSchema = generateNodeSchema({ kind: "Node" });
    const genericSchema = generateGenericSchema({ kind: "Generic" });
    const profileSchema = generateProfileSchema({ kind: "Profile" });
    const templateSchema = generateTemplateSchema({ kind: "Template" });
    const fakeProfileSchema = generateProfileSchema({ kind: "FakeProfileKind" });
    const poolSchema = generateGenericSchema({ kind: "CoreIPAddressPool" });
    const fakeTemplateSchema = generateTemplateSchema({ kind: "FakeTemplateKind" });

    store.set(nodeSchemasAtom, [nodeSchema]);
    store.set(genericSchemasAtom, [genericSchema, poolSchema]);
    store.set(profileSchemasAtom, [profileSchema, fakeProfileSchema]);
    store.set(templateSchemasAtom, [templateSchema, fakeTemplateSchema]);
  });

  describe("when source is the user", () => {
    it("returns current object field's value when value is not from profile", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });

      const profiles: Array<ProfileData> = [
        {
          id: "profile1",
          display_label: "Profile 1",
          __typename: "FakeProfileKind",
          field1: {
            value: "test-value-form-profile",
          },
        },
      ];

      const objectData = {
        field1: generateNodeAttributeWithMetadata({ value: "test-value-from-user" }),
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData, profiles });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "user",
        },
        value: "test-value-from-user",
      });
    });

    it("returns current object field's value when value is not from profile and is null", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });

      const profiles: Array<ProfileData> = [
        {
          id: "profile1",
          display_label: "Profile 1",
          __typename: "FakeProfileKind",
          field1: {
            value: "test-value-form-profile",
          },
        },
      ];

      const objectData = {
        field1: generateNodeAttributeWithMetadata({ value: null }),
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData, profiles });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "user",
        },
        value: null,
      });
    });

    it("returns current object field's value when value is not from profile and is 0", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });

      const profiles: Array<ProfileData> = [
        {
          id: "profile1",
          display_label: "Profile 1",
          __typename: "FakeProfileKind",
          field1: {
            value: "test-value-form-profile",
          },
        },
      ];

      const objectData = {
        field1: generateNodeAttributeWithMetadata({ value: 0 }),
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData, profiles });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "user",
        },
        value: 0,
      });
    });
  });

  describe("when source is profile", () => {
    it("returns profile's value when it exists, current object value is not found", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });

      const profiles: Array<ProfileData> = [
        {
          id: "profile1",
          display_label: "Profile 1",
          __typename: "FakeProfileKind",
          field1: {
            value: "test-value-form-profile",
          },
        },
      ];

      const objectData = {};

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData, profiles });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          label: "Profile 1",
          type: "profile",
          id: "profile1",
          kind: "FakeProfileKind",
        },
        value: "test-value-form-profile",
      });
    });

    it("returns profile's value when it exists, current object field is found and is from profile", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });

      const profiles: Array<ProfileData> = [
        {
          id: "profile1",
          display_label: "Profile 1",
          __typename: "FakeProfileKind",
          field1: {
            value: "test-value-form-profile",
          },
        },
      ];

      const objectData = {
        field1: generateNodeAttributeWithMetadata({
          value: "test-value-form-profile",
          is_from_profile: true,
        }),
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData, profiles });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          label: "Profile 1",
          type: "profile",
          id: "profile1",
          kind: "FakeProfileKind",
        },
        value: "test-value-form-profile",
      });
    });

    it("returns schema's value when profile value is null", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });

      const profiles: Array<ProfileData> = [
        {
          id: "profile1",
          display_label: "Profile 1",
          __typename: "FakeProfileKind",
          field1: {
            value: null,
          },
        },
      ];

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, profiles });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "schema",
        },
        value: null,
      });
    });

    it("returns profile's value when it exists and value is 0", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });

      const profiles: Array<ProfileData> = [
        {
          id: "profile1",
          display_label: "Profile 1",
          __typename: "FakeProfileKind",
          field1: {
            value: 0,
          },
        },
      ];

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, profiles });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          label: "Profile 1",
          type: "profile",
          id: "profile1",
          kind: "FakeProfileKind",
        },
        value: 0,
      });
    });

    it("returns profile's value with the highest priority + order by id ASC", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({
        name: "name",
        unique: true,
        optional: false,
        order_weight: 1000,
        default_value: "test-value-form-schema",
      });

      const profiles: Array<ProfileData> = [
        {
          id: "profile3",
          display_label: "Profile 3",
          __typename: "FakeProfileKind",
          name: {
            value: "third",
          },
          profile_priority: {
            value: 1,
          },
        },
        {
          id: "profile1",
          display_label: "Profile 1",
          __typename: "FakeProfileKind",
          name: {
            value: "first",
          },
          profile_priority: {
            value: 2,
          },
        },
        {
          id: "profile2",
          display_label: "Profile 2",
          __typename: "FakeProfileKind",
          name: {
            value: "second",
          },
          profile_priority: {
            value: 1,
          },
        },
      ];

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, profiles });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          label: "Profile 2",
          type: "profile",
          id: "profile2",
          kind: "FakeProfileKind",
        },
        value: "second",
      });
    });

    it("returns the 1st profile that contains any not null value", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({
        name: "name",
        unique: true,
        optional: false,
        order_weight: 1000,
        default_value: "test-value-form-schema",
      });

      const profiles: Array<ProfileData> = [
        {
          id: "profile1",
          display_label: "Profile 1",
          __typename: "FakeProfileKind",
          name: {
            value: "first",
          },
          profile_priority: {
            value: 2,
          },
        },
        {
          id: "profile2",
          display_label: "Profile 2",
          __typename: "FakeProfileKind",
          name: {
            value: null,
          },
          profile_priority: {
            value: 1,
          },
        },
      ];

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, profiles });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          label: "Profile 1",
          type: "profile",
          id: "profile1",
          kind: "FakeProfileKind",
        },
        value: "first",
      });
    });
  });

  describe("when source is schema", () => {
    it("returns schema's default value when it exists, and no profile nor current object field value are provided", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({
        name: "name",
        unique: true,
        optional: false,
        order_weight: 1000,
        default_value: "test-value-form-schema",
      });

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "schema",
        },
        value: "test-value-form-schema",
      });
    });

    it("returns schema's default value when it exists if the value is null", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema();

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "schema",
        },
        value: null,
      });
    });

    it("returns schema's default value when current value has is_default: true", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ default_value: "my-default-value" });

      const objectData = {
        field1: generateNodeAttributeWithMetadata({ value: "my-default-value", is_default: true }),
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "schema",
        },
        value: "my-default-value",
      });
    });
  });

  describe("when source is template", () => {
    it("returns template value when provided", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });
      const objectTemplate: NodeObject = {
        id: "template-id",
        __typename: "FakeTemplate",
        field1: {
          value: "template-value",
        },
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectTemplate });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "template",
          id: "template-id",
          label: "template-id",
          kind: "FakeTemplate",
        },
        value: "template-value",
      });
    });

    it("returns pool value from template when field value is null and source is a pool", () => {
      // GIVEN
      store.set(nodeSchemasAtom, [
        generateNodeSchema({
          kind: "CoreNumberPool",
          inherit_from: ["CoreResourcePool"],
        }),
      ]);

      const attributeSchema = generateAttributeSchema({ name: "field1" });
      const objectTemplate: NodeObjectWithMetadata = {
        id: "template-id",
        __typename: "FakeTemplate",
        field1: {
          value: null,
          is_default: false,
          is_from_profile: false,
          is_protected: false,
          is_visible: true,
          owner: null,
          updated_at: new Date().toISOString(),
          updated_by: null,
          ownership: null,
          sources: { nodes: [], deletedCount: 0 },
          source: {
            id: "pool-id",
            display_label: "My Number Pool",
            __typename: "CoreNumberPool",
          },
        },
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectTemplate });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "pool",
          fromTemplate: true,
          id: "pool-id",
          label: "My Number Pool",
          kind: "CoreNumberPool",
        },
        value: { from_pool: { id: "pool-id" } },
      });
    });

    it("returns pool value from template when field value is null and _from_resource_pool relationship has pool", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "weight", kind: "Number" });
      const objectTemplate: NodeObject = {
        id: "template-id",
        __typename: "FakeTemplate",
        weight: {
          value: null,
        },
        weight_from_resource_pool: {
          node: {
            id: "pool-id",
            display_label: "My Number Pool",
            __typename: "CoreNumberPool",
          },
        },
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectTemplate });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "pool",
          fromTemplate: true,
          id: "pool-id",
          label: "pool-id",
          kind: "CoreNumberPool",
        },
        value: { from_pool: { id: "pool-id" } },
      });
    });

    it("returns null when template field value is null and source is not a pool", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });
      const objectTemplate: NodeObjectWithMetadata = {
        id: "template-id",
        __typename: "FakeTemplate",
        field1: {
          value: null,
          is_default: false,
          is_from_profile: false,
          is_protected: false,
          is_visible: true,
          owner: null,
          updated_at: new Date().toISOString(),
          updated_by: null,
          ownership: null,
          sources: { nodes: [], deletedCount: 0 },
          source: {
            id: "some-id",
            display_label: "Some Source",
            __typename: "TestNode",
          },
        },
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectTemplate });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "schema",
        },
        value: null,
      });
    });

    it("returns null value when template field value is null", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "field1" });
      const objectTemplate: NodeObject = {
        id: "template-id",
        __typename: "FakeTemplate",
        field1: {
          value: null,
        },
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectTemplate });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "schema",
        },
        value: null,
      });
    });

    it("returns template when source is template", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({
        name: "field1",
        default_value: "my-default-value",
      });

      const objectData = {
        field1: generateNodeAttributeWithMetadata({
          value: "my-value",
          source: { id: "template-id", display_label: "Template", __typename: "FakeTemplateKind" },
        }),
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          id: "template-id",
          kind: "FakeTemplateKind",
          label: "Template",
          type: "template",
        },
        value: "my-value",
      });
    });
  });

  describe("when source is pool", () => {
    it("returns object value when assigned from a pool", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({
        name: "field1",
        default_value: "my-default-value",
      });

      const objectData = {
        field1: generateNodeAttributeWithMetadata({
          value: "my-default-value",
          source: { id: "pool-id", display_label: "Fake pool", __typename: "CoreIPAddressPool" },
        }),
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "pool",
          id: "pool-id",
          label: "Fake pool",
          kind: "CoreIPAddressPool",
        },
        value: "my-default-value",
      });
    });

    it("returns the pool id and the current number when a number pool tracks the number", () => {
      // GIVEN
      store.set(nodeSchemasAtom, [
        generateNodeSchema({ kind: "CoreNumberPool", inherit_from: ["CoreResourcePool"] }),
      ]);
      const attributeSchema = generateAttributeSchema({ name: "vlan_id", kind: "Number" });

      const objectData = {
        vlan_id: generateNodeAttributeWithMetadata({
          value: 42,
          source: { id: "pool-id", display_label: "VLAN pool", __typename: "CoreNumberPool" },
        }),
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "pool",
          id: "pool-id",
          label: "VLAN pool",
          kind: "CoreNumberPool",
        },
        value: { from_pool: { id: "pool-id", number: 42 } },
      });
    });
  });

  describe("when attribute has _from_resource_pool relationship set", () => {
    it("returns pool value when _from_resource_pool relationship has a node", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "weight", kind: "Number" });

      const objectData = {
        weight: generateNodeAttributeWithMetadata({ value: null, is_default: true }),
        weight_from_resource_pool: {
          node: { id: "pool-id", display_label: "My Number Pool", __typename: "CoreNumberPool" },
        } as any,
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "pool",
          id: "pool-id",
          label: "pool-id",
          kind: "CoreNumberPool",
        },
        value: { from_pool: { id: "pool-id" } },
      });
    });

    it("returns pool value when is_default is false and _from_resource_pool relationship has a node", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "weight", kind: "Number" });

      const objectData = {
        weight: generateNodeAttributeWithMetadata({ value: 10 }),
        weight_from_resource_pool: {
          node: { id: "pool-id", display_label: "My Number Pool", __typename: "CoreNumberPool" },
        } as any,
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "pool",
          id: "pool-id",
          label: "pool-id",
          kind: "CoreNumberPool",
        },
        value: { from_pool: { id: "pool-id" } },
      });
    });

    it("returns schema default when is_default is true and _from_resource_pool relationship has no node", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "weight", kind: "Number" });

      const objectData = {
        weight: generateNodeAttributeWithMetadata({ value: null, is_default: true }),
        weight_from_resource_pool: { node: null } as any,
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: {
          type: "schema",
        },
        value: null,
      });
    });

    it("does not return pool value when _from_resource_pool relationship has no node", () => {
      // GIVEN
      const attributeSchema = generateAttributeSchema({ name: "weight", kind: "Number" });

      const objectData = {
        weight: generateNodeAttributeWithMetadata({ value: 42 }),
        weight_from_resource_pool: { node: null } as any,
      };

      // WHEN
      const defaultValue = getAttributeDefaultValue({ attributeSchema, objectData });

      // THEN
      expect(defaultValue).to.deep.equal({
        source: { type: "user" },
        value: 42,
      });
    });
  });
});
