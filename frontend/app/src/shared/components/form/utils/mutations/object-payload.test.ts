import { describe, expect, it } from "vitest";

import {
  RELATIONSHIP_BULK_ADD_PREFIX,
  RELATIONSHIP_BULK_REMOVE_PREFIX,
} from "@/shared/components/form/constants";
import type {
  AttributeValueFromPool,
  AttributeValueFromProfile,
  BulkEdit,
  FormAttributeValue,
  FormBulkLineageMetadata,
  FormBulkLineageMetadataValue,
  FormFieldLineageMetadata,
  FormFieldValue,
  FormLineageMetadataValue,
  FormOwnersValue,
  FormRelationshipValue,
  RelationshipValueFromPool,
} from "@/shared/components/form/type";
import {
  getBulkUpdateObjectPayload,
  getCreateObjectPayload,
  getPoolAllocationPayload,
  getUpdateObjectPayload,
} from "@/shared/components/form/utils/mutations/object-payload";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import type { NodeSchema } from "@/entities/schema/domain/model/schema";

import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
  generateTemplateSchema,
} from "../../../../../../tests/fake/schema";

const schemaWith = ({
  attributes = [],
  relationships = [],
}: Partial<Pick<NodeSchema, "attributes" | "relationships">> = {}) =>
  generateNodeSchema({ attributes, relationships });

const TEXT_FIELDS_SCHEMA = schemaWith({
  attributes: [
    generateAttributeSchema({ name: "field1", kind: "Text" }),
    generateAttributeSchema({ name: "field2", kind: "Text" }),
  ],
});

const POOL_RELATIONSHIPS_SCHEMA = schemaWith({
  relationships: [
    generateRelationshipSchema({ name: "primary_address", cardinality: "one" }),
    generateRelationshipSchema({ name: "prefix", cardinality: "one" }),
  ],
});

describe("getCreateObjectPayload", () => {
  it("returns empty if nothing is submitted", () => {
    const submittedValues: Record<string, FormFieldValue> = {};

    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({});
  });

  it("leaves out a value the schema has no attribute or relationship for", () => {
    // GIVEN
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "value1" },
      unknown: { source: { type: "user" }, value: "value2" },
    };

    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    // THEN
    expect(mutationData).toStrictEqual({ field1: { value: "value1" } });
  });

  it("leaves out the file a file form uploads beside the attributes", () => {
    // GIVEN
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "description" },
      file: { source: { type: "user" }, value: "config.txt" },
    };

    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    // THEN
    expect(mutationData).toStrictEqual({ field1: { value: "description" } });
  });

  it("keeps items if value is null and it's from the user", () => {
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: null },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { value: null },
    });
  });

  it("removes items if value is from schema's default value", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: {
        source: { type: "schema" },
        value: "value1",
      },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: {
        source: { type: "schema" },
        value: "value1",
      },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({});
  });

  it("removes items if value is from profile", () => {
    const profileFieldValue: AttributeValueFromProfile = {
      source: {
        type: "profile",
        kind: "FakeProfileKind",
        id: "profile-id",
        label: "Profile 1",
      },
      value: "value1",
    };

    const submittedValues: Record<string, FormAttributeValue> = {
      field1: profileFieldValue,
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: { field1: profileFieldValue },
      submittedValues,
    });

    expect(mutationData).to.deep.equal({});
  });

  it("keeps attribute value if it's from user input", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: {
        source: {
          type: "profile",
          kind: "FakeProfileKind",
          id: "profile-id",
          label: "Profile 1",
        },
        value: "value1",
      },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: {
        source: { type: "user" },
        value: "value2",
      },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { value: "value2" },
    });
  });

  it("keeps relationship with cardinality one's value if it's from user input", () => {
    const objectSchema = schemaWith({
      relationships: [generateRelationshipSchema({ name: "relationship1", cardinality: "one" })],
    });
    const initialValues: Record<string, FormRelationshipValue> = {
      relationship1: {
        source: { type: "schema" },
        value: null,
      },
    };
    const submittedValues: Record<string, FormRelationshipValue> = {
      relationship1: {
        source: { type: "user" },
        value: {
          id: "relationship-id",
          display_label: "Relationship 1",
          __typename: "relationship",
        },
      },
    };

    const mutationData = getCreateObjectPayload({ objectSchema, initialValues, submittedValues });

    expect(mutationData).to.deep.equal({
      relationship1: { peer: { id: "relationship-id" } },
    });
  });

  it("keeps relationship with cardinality one's value if it's from pool", () => {
    const objectSchema = schemaWith({
      relationships: [generateRelationshipSchema({ name: "relationship1", cardinality: "one" })],
    });
    const initialValues: Record<string, FormRelationshipValue> = {
      relationship1: {
        source: { type: "schema" },
        value: null,
      },
    };
    const submittedValues: Record<string, FormRelationshipValue> = {
      relationship1: {
        source: {
          type: "pool",
          label: "test name pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id" } },
      },
    };

    const mutationData = getCreateObjectPayload({ objectSchema, initialValues, submittedValues });

    expect(mutationData).to.deep.equal({
      relationship1: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  it("includes the requested prefixlen on a direct from-pool relationship", () => {
    const submittedValues: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", prefixLength: 32 } },
      },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id", prefixlen: 32 } } },
    });
  });

  it("omits both prefix length and allocated kind when neither override is set", () => {
    const submittedValues: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id" } },
      },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  it("sends the owners and sources of a relationship next to the pool it is allocated from", () => {
    const submittedValues: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id" } },
        metadata: {
          own: {
            owners: {
              status: "has-owners",
              owners: {
                nodes: [{ id: "group-1", display_label: "NetOps", __typename: "CoreAccountGroup" }],
                deletedIds: [],
              },
            },
            sources: {
              nodes: [{ id: "repo-1", display_label: "CRM", __typename: "CoreRepository" }],
              deletedIds: [],
            },
          },
        },
      },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      primary_address: {
        peer: { from_pool: { id: "pool-id" } },
        owners: [{ id: "group-1" }],
        sources: [{ id: "repo-1" }],
      },
    });
  });

  it("sends the owners of a number next to the pool it is allocated from", () => {
    const objectSchema = schemaWith({
      attributes: [generateAttributeSchema({ name: "vlan_id", kind: "Number" })],
    });
    const submittedValues: Record<string, FormFieldValue> = {
      vlan_id: {
        source: { type: "pool", label: "VLAN ids pool", id: "pool-id", kind: "CoreNumberPool" },
        value: { from_pool: { id: "pool-id" } },
        metadata: {
          own: {
            owners: {
              status: "has-owners",
              owners: {
                nodes: [{ id: "group-1", display_label: "NetOps", __typename: "CoreAccountGroup" }],
                deletedIds: [],
              },
            },
            sources: { nodes: [], deletedIds: [] },
          },
        },
      },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      vlan_id: { value: null, from_pool: { id: "pool-id" }, owners: [{ id: "group-1" }] },
    });
  });

  it("includes the chosen allocated kind as address_type on a direct from-pool relationship", () => {
    const submittedValues: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
      },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id", address_type: "IpamIPAddress" } } },
    });
  });

  it("includes the chosen allocated kind as prefix_type for an IP prefix pool", () => {
    const submittedValues: Record<string, FormRelationshipValue> = {
      prefix: {
        source: { type: "pool", label: "Supernet pool", id: "pool-id", kind: "CoreIPPrefixPool" },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPPrefix", prefixLength: 26 } },
      },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      prefix: { peer: { from_pool: { id: "pool-id", size: 26, prefix_type: "IpamIPPrefix" } } },
    });
  });

  it("sends an already allocated peer directly without requesting another allocation", () => {
    const mutationData = getCreateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues: undefined,
      submittedValues: {
        primary_address: {
          source: {
            type: "pool",
            label: "Loopbacks pool",
            id: "pool-id",
            kind: "CoreIPAddressPool",
          },
          value: { id: "address-id", __typename: "IpamIPAddress", display_label: "10.0.0.1/32" },
        },
      },
    });

    expect(mutationData).toStrictEqual({ primary_address: { peer: { id: "address-id" } } });
  });

  describe("Number attribute served by a number pool", () => {
    const objectSchema = schemaWith({
      attributes: [generateAttributeSchema({ name: "vlan_id", kind: "Number" })],
    });

    it("sends only the typed number when no pool is picked", () => {
      const submittedValues: Record<string, FormFieldValue> = {
        vlan_id: { source: { type: "user" }, value: 42 },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({ vlan_id: { value: 42 } });
    });

    it("asks the picked pool for its next free number when no number is typed", () => {
      const submittedValues: Record<string, FormAttributeValue> = {
        vlan_id: {
          source: { type: "pool", label: "VLAN ids pool", id: "pool-b", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-b" } },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: null, from_pool: { id: "pool-b" } },
      });
    });

    it("asks for the next free number when the number input was cleared", () => {
      const submittedValues: Record<string, FormAttributeValue> = {
        vlan_id: {
          source: { type: "pool", label: "VLAN ids pool", id: "pool-b", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-b", number: null } },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: null, from_pool: { id: "pool-b" } },
      });
    });

    it("sends the typed number with the picked pool so the pool records it", () => {
      const submittedValues: Record<string, FormAttributeValue> = {
        vlan_id: {
          source: { type: "pool", label: "VLAN ids pool", id: "pool-b", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-b", number: 42 } },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: 42, from_pool: { id: "pool-b" } },
      });
    });

    it("sends a typed 0 rather than treating it as empty", () => {
      const submittedValues: Record<string, FormAttributeValue> = {
        vlan_id: {
          source: { type: "pool", label: "VLAN ids pool", id: "pool-b", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-b", number: 0 } },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: 0, from_pool: { id: "pool-b" } },
      });
    });

    it("sends nothing after the pool tab was visited and left without picking", () => {
      const submittedValues: Record<string, FormFieldValue> = {
        vlan_id: { source: null, value: null },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({});
    });
  });

  describe("Resource pool from-pool relationship", () => {
    const ipAddressSchema = schemaWith({
      relationships: [
        generateRelationshipSchema({ name: "ip_address", cardinality: "one" }),
        generateRelationshipSchema({ name: "ip_address_from_resource_pool", cardinality: "one" }),
      ],
    });

    it("sends only the pool id on the _from_resource_pool field, since its peer is the pool kind (dropping the allocated kind)", () => {
      // `<rel>_from_resource_pool` is a plain RelatedNodeInput: sending `address_type` there is rejected before any resolver runs.
      const submittedValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "pool", label: "test pool", id: "pool-id", kind: "CoreIPAddressPool" },
          value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("sends only the pool id on the _from_resource_pool field, since its peer is the pool kind (dropping the prefix length)", () => {
      const submittedValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "pool", label: "test pool", id: "pool-id", kind: "CoreIPAddressPool" },
          value: { from_pool: { id: "pool-id", prefixLength: 24 } },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("splits pool value to from-pool relationship when the schema has one", () => {
      const submittedValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: {
            type: "pool",
            label: "test pool",
            id: "pool-id",
            kind: "CoreIPAddressPool",
          },
          value: { from_pool: { id: "pool-id" } },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("splits number attribute pool value to from-pool relationship", () => {
      const objectSchema = schemaWith({
        attributes: [generateAttributeSchema({ name: "weight", kind: "Number" })],
        relationships: [
          generateRelationshipSchema({ name: "weight_from_resource_pool", cardinality: "one" }),
        ],
      });
      const submittedValues: Record<string, FormAttributeValue> = {
        weight: {
          source: {
            type: "pool",
            label: "My Pool",
            id: "pool-id",
            kind: "CoreNumberPool",
          },
          value: { from_pool: { id: "pool-id" } },
        } as any,
      };

      const mutationData = getCreateObjectPayload({
        objectSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        weight_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("only sends direct value when user selects a direct value", () => {
      const submittedValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: {
            id: "ip-id",
            display_label: "10.0.0.1",
            __typename: "InfraIPAddress",
          },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: { id: "ip-id" } },
      });
    });

    it("excludes pool value when it comes from template", () => {
      const submittedValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: {
            type: "pool",
            fromTemplate: true,
            label: "Loopbacks pool",
            id: "pool-id",
            kind: "CoreIPAddressPool",
          },
          value: {
            id: "pool-id",
            display_label: "Loopbacks pool",
            __typename: "CoreIPAddressPool",
          },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues: undefined,
        submittedValues,
        objectTemplateId: "template-id",
      });

      expect(mutationData).to.deep.equal({
        object_template: { peer: { id: "template-id" } },
      });
    });

    it("includes pool value when user selects pool manually", () => {
      const submittedValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: {
            type: "pool",
            label: "User selected pool",
            id: "user-pool-id",
            kind: "CoreIPAddressPool",
          },
          value: { from_pool: { id: "user-pool-id" } },
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues: undefined,
        submittedValues,
        objectTemplateId: "template-id",
      });

      expect(mutationData).to.deep.equal({
        object_template: { peer: { id: "template-id" } },
        ip_address_from_resource_pool: { peer: { id: "user-pool-id" } },
      });
    });

    it("leaves out a relationship that the user cleared, since a new object has no peers to remove", () => {
      const submittedValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: null,
        },
      };

      const mutationData = getCreateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues: undefined,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({});
    });
  });

  it("keeps relationship with cardinality many's value if it's from user input", () => {
    const objectSchema = schemaWith({
      relationships: [generateRelationshipSchema({ name: "relationship1", cardinality: "many" })],
    });
    const initialValues: Record<string, FormRelationshipValue> = {
      relationship1: {
        source: { type: "schema" },
        value: null,
      },
    };
    const submittedValues: Record<string, FormRelationshipValue> = {
      relationship1: {
        source: { type: "user" },
        value: [
          {
            id: "relationship-id",
            display_label: "Relationship 1",
            __typename: "relationship",
          },
        ],
      },
    };

    const mutationData = getCreateObjectPayload({ objectSchema, initialValues, submittedValues });

    expect(mutationData).to.deep.equal({
      relationship1: { peers: [{ id: "relationship-id" }] },
    });
  });

  it("set value as null if value is an empty string", () => {
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "" },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { value: null },
    });
  });

  it("keeps items if value is 0", () => {
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: 0 },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { value: 0 },
    });
  });

  it("does not include field whose source is template", () => {
    const submittedValues: Record<string, FormFieldValue> = {
      field1: {
        source: {
          type: "template",
          id: "template-id",
          label: "Template 1",
          kind: "Template",
        },
        value: "template-value",
      },
      field2: { source: { type: "user" }, value: 0 },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: undefined,
      submittedValues,
      objectTemplateId: "template-id",
    });

    expect(mutationData).to.deep.equal({
      object_template: { peer: { id: "template-id" } },
      field2: { value: 0 },
    });
  });

  it("includes object_template in mutation data even with no template fields", () => {
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "value1" },
    };

    const mutationData = getCreateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: undefined,
      submittedValues,
      objectTemplateId: "template-id",
    });

    expect(mutationData).to.deep.equal({
      field1: { value: "value1" },
      object_template: { peer: { id: "template-id" } },
    });
  });

  describe("Attribute of kind list", () => {
    const objectSchema = schemaWith({
      attributes: [generateAttributeSchema({ name: "listField", kind: "List" })],
    });

    it("set correctly attribute of kind list when value is from schema", () => {
      const initialValues: Record<string, FormAttributeValue> = {
        listField: { source: { type: "schema" }, value: ["item1"] },
      };
      const submittedValues: Record<string, FormAttributeValue> = {
        listField: { source: { type: "schema" }, value: ["item1"] },
      };

      const mutationData = getCreateObjectPayload({ objectSchema, initialValues, submittedValues });

      expect(mutationData).to.deep.equal({});
    });

    it("set correctly attribute of kind list when value is from user", () => {
      const initialValues: Record<string, FormAttributeValue> = {
        listField: { source: null, value: null },
      };
      const submittedValues: Record<string, FormAttributeValue> = {
        listField: { source: { type: "user" }, value: ["item2", "item3"] },
      };

      const mutationData = getCreateObjectPayload({ objectSchema, initialValues, submittedValues });

      expect(mutationData).to.deep.equal({
        listField: { value: ["item2", "item3"] },
      });
    });

    it("set correctly attribute field if value is from user and is an empty array", () => {
      const initialValues: Record<string, FormAttributeValue> = {
        listField: { source: { type: "schema" }, value: ["item1"] },
      };
      const submittedValues: Record<string, FormAttributeValue> = {
        listField: { source: { type: "user" }, value: [] },
      };

      const mutationData = getCreateObjectPayload({ objectSchema, initialValues, submittedValues });

      expect(mutationData).to.deep.equal({
        listField: { value: [] },
      });
    });
  });
});

describe("getUpdateObjectPayload", () => {
  it("returns empty if nothing is submitted", () => {
    const submittedValues: Record<string, FormAttributeValue> = {};

    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues: undefined,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({});
  });

  it("leaves out a changed value the schema has no attribute or relationship for", () => {
    // GIVEN
    const initialValues: Record<string, FormAttributeValue> = {
      unknown: { source: { type: "user" }, value: "old-value" },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      unknown: { source: { type: "user" }, value: "new-value" },
    };

    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    // THEN
    expect(mutationData).toStrictEqual({});
  });

  it("leaves a field unchanged when the form no longer holds its value", () => {
    // GIVEN
    const initialValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "value1" },
      field2: { source: { type: "user" }, value: "old-value" },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field2: { source: { type: "user" }, value: "new-value" },
    };

    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    // THEN
    expect(mutationData).toStrictEqual({ field2: { value: "new-value" } });
  });

  it("keeps value if it's from the user", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "old-value" },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "test-value" },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { value: "test-value" },
    });
  });

  it("clears a list attribute with an empty list, since the backend ignores a null attribute", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: ["test"] },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: [] },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { value: [] },
    });
  });

  it("set value to null if it's from the user and is an empty string", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "old-value" },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "" },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { value: null },
    });
  });

  it("set attribute to null if it's from the user and value is null", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "old-value" },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: null },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { value: null },
    });
  });

  it("set relationship to null if it's from the user and value is null", () => {
    const objectSchema = schemaWith({
      relationships: [generateRelationshipSchema({ name: "relationship1", cardinality: "one" })],
    });
    const initialValues: Record<string, FormRelationshipValue> = {
      relationship1: {
        source: { type: "schema" },
        value: null,
      },
    };
    const submittedValues: Record<string, FormRelationshipValue> = {
      relationship1: { source: { type: "user" }, value: null },
    };

    const mutationData = getUpdateObjectPayload({ objectSchema, initialValues, submittedValues });

    expect(mutationData).to.deep.equal({
      relationship1: { peer: null },
    });
  });

  it("removes field if value and source are not updated", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "old-value" },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "old-value" },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({});
  });

  it("keeps field if source is updated", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "schema" }, value: "value1" },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "value1" },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { value: "value1" },
    });
  });

  it("keeps field if source change from user to pool", () => {
    const objectSchema = schemaWith({
      relationships: [generateRelationshipSchema({ name: "field1", cardinality: "one" })],
    });
    const initialValues: Record<string, FormRelationshipValue> = {
      field1: {
        source: { type: "user" },
        value: { id: "value1", display_label: "value1", __typename: "FakeResource" },
      },
    };
    const submittedValues: Record<string, RelationshipValueFromPool> = {
      field1: {
        source: {
          type: "pool",
          label: "test name pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: {
          from_pool: { id: "pool-id" },
        },
      },
    };

    const mutationData = getUpdateObjectPayload({ objectSchema, initialValues, submittedValues });

    expect(mutationData).to.deep.equal({
      field1: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  it("includes the requested prefixlen on a direct from-pool relationship", () => {
    const initialValues: Record<string, FormRelationshipValue> = {
      primary_address: { source: { type: "user" }, value: null },
    };
    const submittedValues: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", prefixLength: 24 } },
      },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id", prefixlen: 24 } } },
    });
  });

  it("omits prefixlen on a direct from-pool relationship when none was entered", () => {
    const initialValues: Record<string, FormRelationshipValue> = {
      primary_address: { source: { type: "user" }, value: null },
    };
    // The nested prefix-length field registers an undefined value when untouched;
    // it must not be serialized as `prefixlen: undefined` (invalid GraphQL).
    const submittedValues: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", prefixLength: undefined } },
      },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  it("skips the update when the same pool is reselected, even with a different prefixlen", () => {
    // Allocation is idempotent on the reservation identifier, so re-selecting the
    // same pool cannot change an existing allocation's mask — it is a no-op.
    const initialValues: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", prefixLength: 32 } },
      },
    };
    const submittedValues: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", prefixLength: 28 } },
      },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({});
  });

  it("skips the update when the same pool is reselected with the kind it already allocated", () => {
    const initialValues: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { id: "addr-1", display_label: "10.0.0.31/24", __typename: "IpamIPAddress" },
      },
    };
    const submittedValues: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
      },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({});
  });

  it("sends the update when the same pool is reselected with a different allocated kind", () => {
    const initialValues: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { id: "addr-1", display_label: "10.0.0.31/24", __typename: "IpamIPAddress" },
      },
    };
    const submittedValues: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", allocatedKind: "InfraIPAddress" } },
      },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).toEqual({
      primary_address: {
        peer: { from_pool: { id: "pool-id", address_type: "InfraIPAddress" } },
      },
    });
  });

  it("includes the chosen allocated kind as address_type on a direct from-pool relationship", () => {
    const initialValues: Record<string, FormRelationshipValue> = {
      primary_address: { source: { type: "user" }, value: null },
    };
    const submittedValues: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
      },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id", address_type: "IpamIPAddress" } } },
    });
  });

  it("includes the chosen allocated kind as prefix_type for an IP prefix pool", () => {
    const initialValues: Record<string, FormRelationshipValue> = {
      prefix: { source: { type: "user" }, value: null },
    };
    const submittedValues: Record<string, RelationshipValueFromPool> = {
      prefix: {
        source: { type: "pool", label: "Supernet pool", id: "pool-id", kind: "CoreIPPrefixPool" },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPPrefix", prefixLength: 26 } },
      },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      prefix: { peer: { from_pool: { id: "pool-id", size: 26, prefix_type: "IpamIPPrefix" } } },
    });
  });

  it("omits the allocated kind on a direct from-pool relationship when none was chosen", () => {
    const initialValues: Record<string, FormRelationshipValue> = {
      primary_address: { source: { type: "user" }, value: null },
    };
    const submittedValues: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: {
          type: "pool",
          label: "Loopbacks pool",
          id: "pool-id",
          kind: "CoreIPAddressPool",
        },
        value: { from_pool: { id: "pool-id", allocatedKind: undefined } },
      },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  describe("Number attribute served by a number pool", () => {
    const objectSchema = schemaWith({
      attributes: [generateAttributeSchema({ name: "vlan_id", kind: "Number" })],
    });

    it("sends only the typed number when no pool tracks it", () => {
      const initialValues: Record<string, FormAttributeValue> = {
        vlan_id: { source: { type: "user" }, value: 10 },
      };
      const submittedValues: Record<string, FormAttributeValue> = {
        vlan_id: { source: { type: "user" }, value: 42 },
      };

      const mutationData = getUpdateObjectPayload({ objectSchema, initialValues, submittedValues });

      expect(mutationData).to.deep.equal({ vlan_id: { value: 42 } });
    });

    const fromNumberPool = (poolId: string, number: number | null): AttributeValueFromPool => ({
      source: { type: "pool", label: `pool ${poolId}`, id: poolId, kind: "CoreNumberPool" },
      value: { from_pool: { id: poolId, number } },
    });

    const untrackedDefault: FormAttributeValue = { source: { type: "user" }, value: 10 };
    const trackedDefault = fromNumberPool("pool-p", 10);

    it.each([
      {
        title: "adopts the current number into the picked pool when no pool tracks it",
        initialValue: untrackedDefault,
        submittedValue: fromNumberPool("pool-b", 10),
        expected: { vlan_id: { value: 10, from_pool: { id: "pool-b" } } },
      },
      {
        title:
          "asks the picked pool for its next number when no pool tracks it and the number is emptied",
        initialValue: untrackedDefault,
        submittedValue: fromNumberPool("pool-b", null),
        expected: { vlan_id: { value: null, from_pool: { id: "pool-b" } } },
      },
      {
        title: "sends nothing when the tracked number and its pool are left unchanged",
        initialValue: trackedDefault,
        submittedValue: fromNumberPool("pool-p", 10),
        expected: {},
      },
      {
        title: "sends the new number with the same pool when the tracked number changes",
        initialValue: trackedDefault,
        submittedValue: fromNumberPool("pool-p", 42),
        expected: { vlan_id: { value: 42, from_pool: { id: "pool-p" } } },
      },
      {
        title: "sends an empty number with the same pool when the tracked number is emptied",
        initialValue: trackedDefault,
        submittedValue: fromNumberPool("pool-p", null),
        expected: { vlan_id: { value: null, from_pool: { id: "pool-p" } } },
      },
      {
        title: "moves the tracked number to another pool",
        initialValue: trackedDefault,
        submittedValue: fromNumberPool("pool-b", 10),
        expected: { vlan_id: { value: 10, from_pool: { id: "pool-b" } } },
      },
      {
        title: "asks another pool for its next number when the tracked number is emptied",
        initialValue: trackedDefault,
        submittedValue: fromNumberPool("pool-b", null),
        expected: { vlan_id: { value: null, from_pool: { id: "pool-b" } } },
      },
      {
        title: "removes the number from its pool when a number is typed on the value tab",
        initialValue: trackedDefault,
        submittedValue: { source: { type: "user" }, value: 42 } satisfies FormAttributeValue,
        expected: { vlan_id: { value: 42, from_pool: null } },
      },
      {
        title: "removes the number from its pool when the same number is typed on the value tab",
        initialValue: trackedDefault,
        submittedValue: { source: { type: "user" }, value: 10 } satisfies FormAttributeValue,
        expected: { vlan_id: { value: 10, from_pool: null } },
      },
      {
        title: "removes the number from its pool when the value tab is emptied",
        initialValue: trackedDefault,
        submittedValue: { source: { type: "user" }, value: null } satisfies FormAttributeValue,
        expected: { vlan_id: { value: null, from_pool: null } },
      },
      {
        title: "removes the number from its pool when it is reset to the schema default",
        initialValue: trackedDefault,
        submittedValue: { source: { type: "schema" }, value: 5 } satisfies FormAttributeValue,
        expected: { vlan_id: { is_default: true, from_pool: null } },
      },
      {
        title: "resets an untracked number to the schema default without naming a pool",
        initialValue: untrackedDefault,
        submittedValue: { source: { type: "schema" }, value: 5 } satisfies FormAttributeValue,
        expected: { vlan_id: { is_default: true } },
      },
      {
        title: "sends nothing when the value tab is visited and the pool default is restored",
        initialValue: trackedDefault,
        submittedValue: trackedDefault,
        expected: {},
      },
    ])("$title", ({ initialValue, submittedValue, expected }) => {
      const mutationData = getUpdateObjectPayload({
        objectSchema,
        initialValues: { vlan_id: initialValue },
        submittedValues: { vlan_id: submittedValue },
      });

      expect(mutationData).to.deep.equal(expected);
    });

    it("clears the from-pool relationship instead of sending a null pool for a template-backed number", () => {
      const templateBackedSchema = schemaWith({
        attributes: [generateAttributeSchema({ name: "vlan_id", kind: "Number" })],
        relationships: [
          generateRelationshipSchema({ name: "vlan_id_from_resource_pool", cardinality: "one" }),
        ],
      });
      const initialValues: Record<string, FormAttributeValue> = {
        vlan_id: {
          source: { type: "pool", label: "pool P", id: "pool-p", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-p" } },
        },
      };
      const submittedValues: Record<string, FormAttributeValue> = {
        vlan_id: { source: { type: "user" }, value: 42 },
      };

      const mutationData = getUpdateObjectPayload({
        objectSchema: templateBackedSchema,
        initialValues,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: 42 },
        vlan_id_from_resource_pool: { peer: null },
      });
    });
  });

  describe("Resource pool from-pool relationship", () => {
    const ipAddressSchema = schemaWith({
      relationships: [
        generateRelationshipSchema({ name: "ip_address", cardinality: "one" }),
        generateRelationshipSchema({ name: "ip_address_from_resource_pool", cardinality: "one" }),
      ],
    });
    const weightSchema = schemaWith({
      attributes: [generateAttributeSchema({ name: "weight", kind: "Number" })],
      relationships: [
        generateRelationshipSchema({ name: "weight_from_resource_pool", cardinality: "one" }),
      ],
    });

    it("sends only the pool id on the _from_resource_pool field, since its peer is the pool kind", () => {
      // That relationship is a plain RelatedNodeInput: sending either override is rejected before any resolver runs.
      const initialValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: { id: "old-ip", display_label: "10.0.0.1", __typename: "IpamIPAddress" },
        },
      };
      const submittedValues: Record<string, RelationshipValueFromPool> = {
        ip_address: {
          source: { type: "pool", label: "test pool", id: "pool-id", kind: "CoreIPAddressPool" },
          value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
        },
      };

      const mutationData = getUpdateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: null },
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("splits pool value to from-pool relationship when the schema has one", () => {
      const initialValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: { id: "old-ip", display_label: "10.0.0.1", __typename: "InfraIPAddress" },
        },
      };
      const submittedValues: Record<string, RelationshipValueFromPool> = {
        ip_address: {
          source: {
            type: "pool",
            label: "test pool",
            id: "pool-id",
            kind: "CoreIPAddressPool",
          },
          value: { from_pool: { id: "pool-id" } },
        },
      };

      const mutationData = getUpdateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: null },
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("sets from-pool relationship to null when user selects a direct value", () => {
      const initialValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: { id: "old-ip", display_label: "10.0.0.1", __typename: "InfraIPAddress" },
        },
      };
      const submittedValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: {
            id: "new-ip",
            display_label: "10.0.0.2",
            __typename: "InfraIPAddress",
          },
        },
      };

      const mutationData = getUpdateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: { id: "new-ip" } },
        ip_address_from_resource_pool: { peer: null },
      });
    });

    it("splits number attribute pool value using { value: null } for the attribute", () => {
      const initialValues: Record<string, FormAttributeValue> = {
        weight: {
          source: { type: "user" },
          value: 42,
        },
      };
      const submittedValues: Record<string, AttributeValueFromPool> = {
        weight: {
          source: {
            type: "pool",
            label: "My Pool",
            id: "pool-id",
            kind: "CoreNumberPool",
          },
          value: { from_pool: { id: "pool-id" } },
        },
      };

      const mutationData = getUpdateObjectPayload({
        objectSchema: weightSchema,
        initialValues,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        weight: { value: null },
        weight_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("clears pool relationship when user enters a direct number value", () => {
      const initialValues: Record<string, FormAttributeValue> = {
        weight: {
          source: {
            type: "pool",
            label: "My Pool",
            id: "pool-id",
            kind: "CoreNumberPool",
          },
          value: { from_pool: { id: "pool-id" } },
        } as unknown as FormAttributeValue,
      };
      const submittedValues: Record<string, FormAttributeValue> = {
        weight: {
          source: { type: "user" },
          value: 100,
        },
      };

      const mutationData = getUpdateObjectPayload({
        objectSchema: weightSchema,
        initialValues,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        weight: { value: 100 },
        weight_from_resource_pool: { peer: null },
      });
    });

    it("clears pool relationship when user sets number attribute to null", () => {
      const initialValues: Record<string, FormAttributeValue> = {
        weight: {
          source: {
            type: "pool",
            label: "My Pool",
            id: "pool-id",
            kind: "CoreNumberPool",
          },
          value: { from_pool: { id: "pool-id" } },
        } as unknown as FormAttributeValue,
      };
      const submittedValues: Record<string, FormAttributeValue> = {
        weight: {
          source: { type: "user" },
          value: null,
        },
      };

      const mutationData = getUpdateObjectPayload({
        objectSchema: weightSchema,
        initialValues,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        weight: { value: null },
        weight_from_resource_pool: { peer: null },
      });
    });

    it("sets both to null when value is null", () => {
      const initialValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: { id: "old-ip", display_label: "10.0.0.1", __typename: "InfraIPAddress" },
        },
      };
      const submittedValues: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: null,
        },
      };

      const mutationData = getUpdateObjectPayload({
        objectSchema: ipAddressSchema,
        initialValues,
        submittedValues,
      });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: null },
        ip_address_from_resource_pool: { peer: null },
      });
    });
  });

  it("set is_default: true if field if value is from profile", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "value1" },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: {
        source: {
          type: "profile",
          kind: "FakeProfileKind",
          id: "profile-id",
          label: "Profile 1",
        },
        value: "profile1",
      },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { is_default: true },
    });
  });

  it("set is_default: true if field if value is from schema", () => {
    const initialValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "value1" },
    };
    const submittedValues: Record<string, FormAttributeValue> = {
      field1: { source: { type: "schema" }, value: "value2" },
    };

    const mutationData = getUpdateObjectPayload({
      objectSchema: TEXT_FIELDS_SCHEMA,
      initialValues,
      submittedValues,
    });

    expect(mutationData).to.deep.equal({
      field1: { is_default: true },
    });
  });

  describe("Attribute of kind list", () => {
    const objectSchema = schemaWith({
      attributes: [generateAttributeSchema({ name: "listField", kind: "List" })],
    });

    it("set correctly attribute of kind list when initial value is null", () => {
      const initialValues: Record<string, FormAttributeValue> = {
        listField: { source: null, value: null },
      };
      const submittedValues: Record<string, FormAttributeValue> = {
        listField: { source: { type: "user" }, value: ["item2", "item3"] },
      };

      const mutationData = getUpdateObjectPayload({ objectSchema, initialValues, submittedValues });

      expect(mutationData).to.deep.equal({
        listField: { value: ["item2", "item3"] },
      });
    });

    it("set correctly attribute of kind list when initial has items", () => {
      const initialValues: Record<string, FormAttributeValue> = {
        listField: { source: { type: "user" }, value: ["item1"] },
      };
      const submittedValues: Record<string, FormAttributeValue> = {
        listField: { source: { type: "user" }, value: ["item2", "item3"] },
      };

      const mutationData = getUpdateObjectPayload({ objectSchema, initialValues, submittedValues });

      expect(mutationData).to.deep.equal({
        listField: { value: ["item2", "item3"] },
      });
    });
  });
});

describe("getUpdateObjectPayload - bulk relationship fields", () => {
  const ADD_TAGS = `${RELATIONSHIP_BULK_ADD_PREFIX}tags`;
  const REMOVE_TAGS = `${RELATIONSHIP_BULK_REMOVE_PREFIX}tags`;
  const TAGS_SCHEMA = schemaWith({
    relationships: [generateRelationshipSchema({ name: "tags", cardinality: "many" })],
  });
  const initialValues: Record<string, FormRelationshipValue> = {
    [ADD_TAGS]: { source: { type: "user" }, value: [] },
    [REMOVE_TAGS]: { source: { type: "user" }, value: [] },
  };

  it("gives the peers to add and to remove as a list", () => {
    // GIVEN
    const submittedValues: Record<string, FormRelationshipValue> = {
      [ADD_TAGS]: {
        source: { type: "user" },
        value: [{ id: "tag-1", display_label: "red", __typename: "BuiltinTag" }],
      },
      [REMOVE_TAGS]: {
        source: { type: "user" },
        value: [{ id: "tag-2", display_label: "blue", __typename: "BuiltinTag" }],
      },
    };

    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: TAGS_SCHEMA,
      initialValues,
      submittedValues,
    });

    // THEN
    expect(mutationData).toStrictEqual({
      [ADD_TAGS]: [{ id: "tag-1" }],
      [REMOVE_TAGS]: [{ id: "tag-2" }],
    });
  });

  it("removes every peer through the object's own update when the user sets the relationship to empty", () => {
    // GIVEN
    const submittedValues: Record<string, FormRelationshipValue> = {
      [REMOVE_TAGS]: { source: { type: "user" }, value: null },
    };

    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: TAGS_SCHEMA,
      initialValues,
      submittedValues,
    });

    // THEN
    expect(mutationData).toStrictEqual({ tags: { peers: [] } });
  });
});

describe("getCreateObjectPayload - relationships filled by a template or a profile", () => {
  it("removes the peers that a template gave to a relationship the user cleared", () => {
    // GIVEN
    const objectSchema = schemaWith({
      relationships: [
        generateRelationshipSchema({ name: "tags", cardinality: "many" }),
        generateRelationshipSchema({ name: "site", cardinality: "one" }),
      ],
    });
    const initialValues: Record<string, FormRelationshipValue> = {
      tags: {
        source: { type: "template", id: "template-id", kind: "TemplateDevice", label: "Edge" },
        value: [{ id: "tag-red", display_label: "red", __typename: "BuiltinTag" }],
      },
      site: {
        source: { type: "template", id: "template-id", kind: "TemplateDevice", label: "Edge" },
        value: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
      },
    };
    const submittedValues: Record<string, FormRelationshipValue> = {
      tags: { source: { type: "user" }, value: [] },
      site: { source: { type: "user" }, value: null },
    };

    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema,
      initialValues,
      submittedValues,
      objectTemplateId: "template-id",
    });

    // THEN
    expect(mutationData).toStrictEqual({
      object_template: { peer: { id: "template-id" } },
      tags: { peers: [] },
      site: { peer: null },
    });
  });
});

describe("getUpdateObjectPayload - relationships", () => {
  it("removes every peer of a relationship with several peers that the user emptied", () => {
    // GIVEN
    const objectSchema = schemaWith({
      relationships: [generateRelationshipSchema({ name: "tags", cardinality: "many" })],
    });
    const initialValues: Record<string, FormRelationshipValue> = {
      tags: {
        source: { type: "user" },
        value: [{ id: "tag-1", display_label: "red", __typename: "BuiltinTag" }],
      },
    };
    const submittedValues: Record<string, FormRelationshipValue> = {
      tags: { source: { type: "user" }, value: [] },
    };

    // WHEN
    const mutationData = getUpdateObjectPayload({ objectSchema, initialValues, submittedValues });

    // THEN
    expect(mutationData).toStrictEqual({ tags: { peers: [] } });
  });
});

describe("getUpdateObjectPayload - owners and sources", () => {
  const group = (id: string): NodeCore => ({
    id,
    display_label: id,
    __typename: "CoreAccountGroup",
  });

  const METADATA: FormLineageMetadataValue = {
    owners: {
      status: "has-owners",
      owners: {
        nodes: [group("group-netops"), group("group-security")],
        deletedIds: ["group-old"],
      },
    },
    sources: { nodes: [group("repo-1")], deletedIds: [] },
  };

  const payloadFor = (metadata: FormLineageMetadataValue, value = "edge") =>
    getUpdateObjectPayload({
      objectSchema: schemaWith({
        attributes: [generateAttributeSchema({ name: "description", kind: "Text" })],
      }),
      initialValues: {
        description: { source: { type: "user" }, value: "edge", metadata: { own: METADATA } },
      },
      submittedValues: {
        description: { source: { type: "user" }, value, metadata: { own: metadata } },
      },
    });

  it("sends nothing when neither the value nor the metadata changed", () => {
    // WHEN
    const mutationData = payloadFor(METADATA);

    // THEN
    expect(mutationData).toStrictEqual({});
  });

  it("sends only the owners when only the owners changed, keeping the deleted ones", () => {
    // WHEN
    const mutationData = payloadFor({
      ...METADATA,
      owners: {
        status: "has-owners",
        owners: { nodes: [group("group-netops")], deletedIds: ["group-old"] },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      description: { owners: [{ id: "group-netops" }, { id: "group-old" }] },
    });
  });

  it("drops the deleted owners once they are removed", () => {
    // WHEN
    const mutationData = payloadFor({
      ...METADATA,
      owners: {
        status: "has-owners",
        owners: { nodes: [group("group-netops"), group("group-security")], deletedIds: [] },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      description: { owners: [{ id: "group-netops" }, { id: "group-security" }] },
    });
  });

  it.each([
    { status: "not-set", owners: null },
    { status: "no-owner", owners: [] },
  ] as const)("sends $owners as the owners of a field set to $status", ({ status, owners }) => {
    // WHEN
    const mutationData = payloadFor({ ...METADATA, owners: { status } });

    // THEN
    expect(mutationData).toStrictEqual({ description: { owners } });
  });

  it("sends an empty list when every source is removed", () => {
    // WHEN
    const mutationData = payloadFor({ ...METADATA, sources: { nodes: [], deletedIds: [] } });

    // THEN
    expect(mutationData).toStrictEqual({ description: { sources: [] } });
  });

  it("sends the value and the owners together when both changed", () => {
    // WHEN
    const mutationData = payloadFor({ ...METADATA, owners: { status: "no-owner" } }, "core");

    // THEN
    expect(mutationData).toStrictEqual({ description: { value: "core", owners: [] } });
  });

  it("sends the owners of a relationship without its peer", () => {
    // GIVEN
    const peer = { id: "site-1", display_label: "atl1", __typename: "LocationSite" };
    const objectSchema = schemaWith({
      relationships: [generateRelationshipSchema({ name: "site", cardinality: "one" })],
    });

    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema,
      initialValues: {
        site: { source: { type: "user" }, value: peer, metadata: { own: METADATA } },
      },
      submittedValues: {
        site: {
          source: { type: "user" },
          value: peer,
          metadata: { own: { ...METADATA, owners: { status: "not-set" } } },
        },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({ site: { owners: null } });
  });
});

describe("getPoolAllocationPayload", () => {
  it("gives each relationship its peers alone, since a pool does not read relationship objects", () => {
    // GIVEN
    const objectSchema = schemaWith({
      attributes: [generateAttributeSchema({ name: "description", kind: "Text" })],
      relationships: [
        generateRelationshipSchema({ name: "site", cardinality: "one" }),
        generateRelationshipSchema({ name: "tags", cardinality: "many" }),
      ],
    });
    const submittedValues: Record<string, FormFieldValue> = {
      description: { source: { type: "user" }, value: "uplink" },
      site: {
        source: { type: "user" },
        value: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
      },
      tags: {
        source: { type: "user" },
        value: [{ id: "tag-1", display_label: "red", __typename: "BuiltinTag" }],
      },
    };

    // WHEN
    const data = getPoolAllocationPayload({
      objectSchema,
      initialValues: undefined,
      submittedValues,
    });

    // THEN
    expect(data).toStrictEqual({
      description: { value: "uplink" },
      site: { id: "site-1" },
      tags: [{ id: "tag-1" }],
    });
  });
  it("sends no owners or sources, since the pool request does not save them", () => {
    // GIVEN
    const objectSchema = schemaWith({
      attributes: [generateAttributeSchema({ name: "description", kind: "Text" })],
      relationships: [generateRelationshipSchema({ name: "site", cardinality: "one" })],
    });
    const metadata: FormLineageMetadataValue = {
      owners: {
        status: "has-owners",
        owners: {
          nodes: [{ id: "group-1", display_label: "NetOps", __typename: "CoreAccountGroup" }],
          deletedIds: [],
        },
      },
      sources: {
        nodes: [{ id: "repo-1", display_label: "CRM", __typename: "CoreRepository" }],
        deletedIds: [],
      },
    };
    const submittedValues: Record<string, FormFieldValue> = {
      description: { source: { type: "user" }, value: "uplink", metadata: { own: metadata } },
      site: {
        source: { type: "user" },
        value: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
        metadata: { own: metadata },
      },
    };

    // WHEN
    const data = getPoolAllocationPayload({
      objectSchema,
      initialValues: undefined,
      submittedValues,
    });

    // THEN
    expect(data).toStrictEqual({ description: { value: "uplink" }, site: { id: "site-1" } });
  });
});

describe("getPoolAllocationPayload - pool relationships", () => {
  it("gives the pool picked for a field as its ID alone, since a pool does not read relationship objects", () => {
    // GIVEN
    const objectSchema = schemaWith({
      attributes: [generateAttributeSchema({ name: "vlan_id", kind: "Number" })],
      relationships: [
        generateRelationshipSchema({ name: "vlan_id_from_resource_pool", cardinality: "one" }),
      ],
    });
    const submittedValues: Record<string, FormFieldValue> = {
      vlan_id: {
        source: { type: "pool", label: "VLAN ids pool", id: "pool-1", kind: "CoreNumberPool" },
        value: { from_pool: { id: "pool-1" } },
      },
    };

    // WHEN
    const data = getPoolAllocationPayload({
      objectSchema,
      initialValues: undefined,
      submittedValues,
    });

    // THEN
    expect(data).toStrictEqual({ vlan_id_from_resource_pool: { id: "pool-1" } });
  });
});

describe("getCreateObjectPayload - field metadata", () => {
  const group = (id: string): NodeCore => ({
    id,
    display_label: id,
    __typename: "CoreAccountGroup",
  });

  const INHERITED: FormLineageMetadataValue = {
    owners: { status: "not-set" },
    sources: { nodes: [], deletedIds: [] },
  };

  const OWNED: FormLineageMetadataValue = {
    owners: {
      status: "has-owners",
      owners: { nodes: [group("group-netops")], deletedIds: ["group-old"] },
    },
    sources: { nodes: [group("repo-1")], deletedIds: ["repo-old"] },
  };

  const DESCRIPTION_SCHEMA = schemaWith({
    attributes: [generateAttributeSchema({ name: "description", kind: "Text" })],
  });

  const createPayloadFor = (description: FormAttributeValue) =>
    getCreateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: undefined,
      submittedValues: { description },
    });

  it("sends the owners and sources the user set with the value, deleted ones included", () => {
    // GIVEN
    const description: FormAttributeValue = {
      source: { type: "user" },
      value: "edge",
      metadata: { own: OWNED },
    };

    // WHEN
    const mutationData = createPayloadFor(description);

    // THEN
    expect(mutationData).toStrictEqual({
      description: {
        value: "edge",
        owners: [{ id: "group-netops" }, { id: "group-old" }],
        sources: [{ id: "repo-1" }, { id: "repo-old" }],
      },
    });
  });

  it("sends neither owners nor sources when the field inherits its owners and has no source", () => {
    // GIVEN
    const description: FormAttributeValue = {
      source: { type: "user" },
      value: "edge",
      metadata: { own: INHERITED },
    };

    // WHEN
    const mutationData = createPayloadFor(description);

    // THEN
    expect(mutationData).toStrictEqual({ description: { value: "edge" } });
  });

  it("sends an empty owner list when the user chose no owner", () => {
    // GIVEN
    const description: FormAttributeValue = {
      source: { type: "user" },
      value: "edge",
      metadata: { own: { ...INHERITED, owners: { status: "no-owner" } } },
    };

    // WHEN
    const mutationData = createPayloadFor(description);

    // THEN
    expect(mutationData).toStrictEqual({ description: { value: "edge", owners: [] } });
  });

  it("sends the owners alone when the value comes from a profile, leaving the value to it", () => {
    // GIVEN
    const description: FormAttributeValue = {
      source: { type: "profile", id: "edge-profile", kind: "ProfileInfraDevice", label: "Edge" },
      value: "Edge router",
      metadata: { own: OWNED },
    };

    // WHEN
    const mutationData = createPayloadFor(description);

    // THEN
    expect(mutationData).toStrictEqual({
      description: {
        owners: [{ id: "group-netops" }, { id: "group-old" }],
        sources: [{ id: "repo-1" }, { id: "repo-old" }],
      },
    });
  });

  it("sends the owners alone when the value comes from a template, leaving the value to it", () => {
    // GIVEN
    const description: FormAttributeValue = {
      source: { type: "template", id: "edge-template", kind: "TemplateInfraDevice", label: "Edge" },
      value: "Edge router",
      metadata: { own: { ...INHERITED, owners: { status: "no-owner" } } },
    };

    // WHEN
    const mutationData = createPayloadFor(description);

    // THEN
    expect(mutationData).toStrictEqual({ description: { owners: [] } });
  });

  it("sends the owners of a relationship together with its peer", () => {
    // GIVEN
    const primaryAddress: FormRelationshipValue = {
      source: { type: "user" },
      value: { id: "address-1", display_label: "10.0.0.1/32", __typename: "IpamIPAddress" },
      metadata: { own: { ...INHERITED, owners: { status: "no-owner" } } },
    };

    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: POOL_RELATIONSHIPS_SCHEMA,
      initialValues: undefined,
      submittedValues: { primary_address: primaryAddress },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      primary_address: { peer: { id: "address-1" }, owners: [] },
    });
  });
});

describe("object metadata", () => {
  const group = (id: string): NodeCore => ({
    id,
    display_label: id,
    __typename: "CoreAccountGroup",
  });

  const INHERITED: FormLineageMetadataValue = {
    owners: { status: "not-set" },
    sources: { nodes: [], deletedIds: [] },
  };

  const OWNED: FormLineageMetadataValue = {
    owners: { status: "has-owners", owners: { nodes: [group("group-netops")], deletedIds: [] } },
    sources: { nodes: [group("repo-1")], deletedIds: [] },
  };

  const DESCRIPTION_SCHEMA = schemaWith({
    attributes: [generateAttributeSchema({ name: "description", kind: "Text" })],
  });

  it("creates an object with the owners and sources the user set on it", () => {
    const mutationData = getCreateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: undefined,
      submittedValues: {},
      objectLineageMetadata: { initial: INHERITED, submitted: OWNED },
    });

    expect(mutationData).toStrictEqual({
      node_metadata: { owners: [{ id: "group-netops" }], sources: [{ id: "repo-1" }] },
    });
  });

  it("creates an object that inherits its owners without object metadata", () => {
    const mutationData = getCreateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: undefined,
      submittedValues: {},
      objectLineageMetadata: { initial: INHERITED, submitted: INHERITED },
    });

    expect(mutationData).toStrictEqual({});
  });

  it("omits reordered owner and source IDs, including deleted nodes", () => {
    const metadata = (ids: string[]): FormLineageMetadataValue => {
      const nodes = { nodes: ids.map(group), deletedIds: ["deleted"] };
      return { owners: { status: "has-owners", owners: nodes }, sources: nodes };
    };
    expect(
      getUpdateObjectPayload({
        objectSchema: DESCRIPTION_SCHEMA,
        initialValues: {},
        submittedValues: {},
        objectLineageMetadata: { initial: metadata(["a", "b"]), submitted: metadata(["b", "a"]) },
      })
    ).toStrictEqual({});
  });

  it("updates only the object metadata that changed", () => {
    const mutationData = getUpdateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: {},
      submittedValues: {},
      objectLineageMetadata: {
        initial: { ...OWNED, owners: { status: "not-set" } },
        submitted: OWNED,
      },
    });

    expect(mutationData).toStrictEqual({ node_metadata: { owners: [{ id: "group-netops" }] } });
  });

  it("updates the object's sources when they changed", () => {
    const mutationData = getUpdateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: {},
      submittedValues: {},
      objectLineageMetadata: {
        initial: { ...OWNED, sources: { nodes: [], deletedIds: [] } },
        submitted: OWNED,
      },
    });

    expect(mutationData).toStrictEqual({ node_metadata: { sources: [{ id: "repo-1" }] } });
  });

  it("creates an object with its own metadata and each field's metadata apart", () => {
    const mutationData = getCreateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: undefined,
      submittedValues: {
        description: { source: { type: "user" }, value: "uplink", metadata: { own: OWNED } },
      },
      objectLineageMetadata: {
        initial: INHERITED,
        submitted: { ...INHERITED, owners: { status: "no-owner" } },
      },
    });

    expect(mutationData).toStrictEqual({
      node_metadata: { owners: [] },
      description: {
        value: "uplink",
        owners: [{ id: "group-netops" }],
        sources: [{ id: "repo-1" }],
      },
    });
  });

  it("updates an object's own metadata and a field's metadata apart", () => {
    const mutationData = getUpdateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: {
        description: { source: { type: "user" }, value: "uplink", metadata: { own: INHERITED } },
      },
      submittedValues: {
        description: { source: { type: "user" }, value: "uplink", metadata: { own: OWNED } },
      },
      objectLineageMetadata: {
        initial: INHERITED,
        submitted: { ...INHERITED, owners: { status: "no-owner" } },
      },
    });

    expect(mutationData).toStrictEqual({
      node_metadata: { owners: [] },
      description: { owners: [{ id: "group-netops" }], sources: [{ id: "repo-1" }] },
    });
  });

  it("omits a pending owner change if hand-over permission was revoked before saving", () => {
    const mutationData = getUpdateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: {},
      submittedValues: {},
      objectLineageMetadata: { initial: INHERITED, submitted: OWNED },
      metadataPermissions: {
        owners: { isAllowed: false, message: "Denied" },
        sources: { isAllowed: true },
      },
    });
    expect(mutationData).toStrictEqual({ node_metadata: { sources: [{ id: "repo-1" }] } });
  });

  it("sends no object metadata when it did not change", () => {
    const mutationData = getUpdateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: {},
      submittedValues: {},
      objectLineageMetadata: { initial: OWNED, submitted: OWNED },
    });

    expect(mutationData).toStrictEqual({});
  });

  it("sends null owners when the object goes back to inheriting them", () => {
    const mutationData = getUpdateObjectPayload({
      objectSchema: DESCRIPTION_SCHEMA,
      initialValues: {},
      submittedValues: {},
      objectLineageMetadata: {
        initial: OWNED,
        submitted: { ...OWNED, owners: { status: "not-set" } },
      },
    });

    expect(mutationData).toStrictEqual({ node_metadata: { owners: null } });
  });
});

describe("profile and template metadata", () => {
  const group = (id: string): NodeCore => ({
    id,
    display_label: id,
    __typename: "CoreAccountGroup",
  });

  const NOT_SET: FormLineageMetadataValue = {
    owners: { status: "not-set" },
    sources: { nodes: [], deletedIds: [] },
  };

  const NO_OWNER: FormLineageMetadataValue = { ...NOT_SET, owners: { status: "no-owner" } };

  const OWNED: FormLineageMetadataValue = {
    owners: { status: "has-owners", owners: { nodes: [group("group-netops")], deletedIds: [] } },
    sources: { nodes: [group("repo-1")], deletedIds: [] },
  };

  const SECURED: FormLineageMetadataValue = {
    owners: { status: "has-owners", owners: { nodes: [group("group-security")], deletedIds: [] } },
    sources: { nodes: [group("pool-1")], deletedIds: [] },
  };

  const SITE = { id: "site-1", display_label: "atl1", __typename: "LocationSite" };
  const TAG = { id: "tag-1", display_label: "red", __typename: "BuiltinTag" };

  const PROFILE_SCHEMA = generateProfileSchema({
    attributes: [
      generateAttributeSchema({ name: "profile_name", kind: "Text" }),
      generateAttributeSchema({ name: "description", kind: "Text" }),
    ],
    relationships: [
      generateRelationshipSchema({ name: "site", cardinality: "one" }),
      generateRelationshipSchema({ name: "tags", cardinality: "many" }),
    ],
  });

  const TEMPLATE_SCHEMA = generateTemplateSchema({
    attributes: [
      generateAttributeSchema({ name: "template_name", kind: "Text" }),
      generateAttributeSchema({ name: "description", kind: "Text" }),
      generateAttributeSchema({ name: "vlan_id", kind: "Number" }),
    ],
    relationships: [
      generateRelationshipSchema({ name: "primary_address", cardinality: "one" }),
      generateRelationshipSchema({
        name: "primary_address_from_resource_pool",
        cardinality: "one",
      }),
    ],
  });

  const description = (metadata: FormFieldLineageMetadata): FormAttributeValue => ({
    source: { type: "user" },
    value: "edge",
    metadata,
  });

  it("creates a profile that gives owners and sources to its objects and to their fields", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: undefined,
      submittedValues: {
        profile_name: { source: { type: "user" }, value: "edge-profile" },
        description: description({ own: NOT_SET, target: OWNED }),
      },
      objectLineageMetadata: { initial: NOT_SET, submitted: NO_OWNER },
      targetLineageMetadata: { initial: NOT_SET, submitted: OWNED },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      profile_name: { value: "edge-profile" },
      description: { value: "edge" },
      node_metadata: {
        owners: [],
        target_owners: [{ id: "group-netops" }],
        target_sources: [{ id: "repo-1" }],
        target_field_owners: [{ field: "description", owners: [{ id: "group-netops" }] }],
        target_field_sources: [{ field: "description", sources: [{ id: "repo-1" }] }],
      },
    });
  });

  it("creates a profile with a field's own owners and sources on the field, apart from the ones it gives to that field", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: undefined,
      submittedValues: { description: description({ own: SECURED, target: OWNED }) },
      objectLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
      targetLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      description: {
        value: "edge",
        owners: [{ id: "group-security" }],
        sources: [{ id: "pool-1" }],
      },
      node_metadata: {
        target_field_owners: [{ field: "description", owners: [{ id: "group-netops" }] }],
        target_field_sources: [{ field: "description", sources: [{ id: "repo-1" }] }],
      },
    });
  });

  it("creates a profile with only a field's own owners and sources without node metadata", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: undefined,
      submittedValues: { description: description({ own: SECURED, target: NOT_SET }) },
      objectLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
      targetLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      description: {
        value: "edge",
        owners: [{ id: "group-security" }],
        sources: [{ id: "pool-1" }],
      },
    });
  });

  it("creates a profile with no owner on a field, apart from no owner given to that field", () => {
    // WHEN
    const ownNoOwner = getCreateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: undefined,
      submittedValues: { description: description({ own: NO_OWNER, target: NOT_SET }) },
    });
    const targetNoOwner = getCreateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: undefined,
      submittedValues: { description: description({ own: NOT_SET, target: NO_OWNER }) },
    });

    // THEN
    expect(ownNoOwner).toStrictEqual({ description: { value: "edge", owners: [] } });
    expect(targetNoOwner).toStrictEqual({
      description: { value: "edge" },
      node_metadata: { target_field_owners: [{ field: "description", owners: [] }] },
    });
  });

  it("creates a profile with a field's own owners and no value on the field", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: undefined,
      submittedValues: {
        description: { source: null, value: null, metadata: { own: SECURED, target: NOT_SET } },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      description: { owners: [{ id: "group-security" }], sources: [{ id: "pool-1" }] },
    });
  });

  it("creates a profile with both kinds of metadata on a relationship of one peer and of many peers", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: undefined,
      submittedValues: {
        site: {
          source: { type: "user" },
          value: SITE,
          metadata: { own: SECURED, target: NO_OWNER },
        },
        tags: {
          source: { type: "user" },
          value: [TAG],
          metadata: { own: NO_OWNER, target: OWNED },
        },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      site: {
        peer: { id: "site-1" },
        owners: [{ id: "group-security" }],
        sources: [{ id: "pool-1" }],
      },
      tags: { peers: [{ id: "tag-1" }], owners: [] },
      node_metadata: {
        target_field_owners: [
          { field: "site", owners: [] },
          { field: "tags", owners: [{ id: "group-netops" }] },
        ],
        target_field_sources: [{ field: "tags", sources: [{ id: "repo-1" }] }],
      },
    });
  });

  it("creates a profile with a relationship's own owners and no peer, leaving the peers out", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: undefined,
      submittedValues: {
        tags: { source: null, value: null, metadata: { own: SECURED } },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      tags: { owners: [{ id: "group-security" }], sources: [{ id: "pool-1" }] },
    });
  });

  it("creates a template with both kinds of metadata next to a pool for the field's value", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: TEMPLATE_SCHEMA,
      initialValues: undefined,
      submittedValues: {
        primary_address: {
          source: {
            type: "pool",
            label: "Loopbacks pool",
            id: "pool-id",
            kind: "CoreIPAddressPool",
          },
          value: { from_pool: { id: "pool-id" } },
          metadata: { own: SECURED, target: OWNED },
        },
        vlan_id: {
          source: { type: "pool", label: "VLAN ids pool", id: "pool-2", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-2" } },
          metadata: { own: NO_OWNER, target: NO_OWNER },
        },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      primary_address_from_resource_pool: { peer: { id: "pool-id" } },
      primary_address: { owners: [{ id: "group-security" }], sources: [{ id: "pool-1" }] },
      vlan_id: { value: null, from_pool: { id: "pool-2" }, owners: [] },
      node_metadata: {
        target_field_owners: [
          { field: "primary_address", owners: [{ id: "group-netops" }] },
          { field: "vlan_id", owners: [] },
        ],
        target_field_sources: [{ field: "primary_address", sources: [{ id: "repo-1" }] }],
      },
    });
  });

  it("creates a template with both kinds of metadata on a field whose value comes from a profile, leaving the value to it", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: TEMPLATE_SCHEMA,
      initialValues: undefined,
      submittedValues: {
        description: {
          source: { type: "profile", id: "profile-1", kind: "ProfileTestDevice", label: "Edge" },
          value: "Edge router",
          metadata: { own: SECURED, target: NO_OWNER },
        },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      description: { owners: [{ id: "group-security" }], sources: [{ id: "pool-1" }] },
      node_metadata: { target_field_owners: [{ field: "description", owners: [] }] },
    });
  });

  it("creates a template that gives no owner to its objects without giving owners to its fields", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: TEMPLATE_SCHEMA,
      initialValues: undefined,
      submittedValues: { description: description({ own: NOT_SET, target: NOT_SET }) },
      objectLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
      targetLineageMetadata: { initial: NOT_SET, submitted: NO_OWNER },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      description: { value: "edge" },
      node_metadata: { target_owners: [] },
    });
  });

  it("creates a profile that sets no metadata without node metadata", () => {
    // WHEN
    const mutationData = getCreateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: undefined,
      submittedValues: { description: description({ own: NOT_SET, target: NOT_SET }) },
      objectLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
      targetLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
    });

    // THEN
    expect(mutationData).toStrictEqual({ description: { value: "edge" } });
  });

  it("updates only what a profile gives that changed, with null once it gives no owners again", () => {
    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: { description: description({ own: SECURED, target: OWNED }) },
      submittedValues: {
        description: description({
          own: SECURED,
          target: { ...OWNED, owners: { status: "not-set" } },
        }),
      },
      objectLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
      targetLineageMetadata: {
        initial: OWNED,
        submitted: { ...OWNED, sources: { nodes: [], deletedIds: [] } },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      node_metadata: {
        target_sources: [],
        target_field_owners: [{ field: "description", owners: null }],
      },
    });
  });

  it("updates only a field's own owners and sources that changed, without what the profile gives to that field", () => {
    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: { description: description({ own: SECURED, target: OWNED }) },
      submittedValues: {
        description: description({
          own: { ...SECURED, owners: { status: "no-owner" } },
          target: OWNED,
        }),
      },
      objectLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
      targetLineageMetadata: { initial: NOT_SET, submitted: NOT_SET },
    });

    // THEN
    expect(mutationData).toStrictEqual({ description: { owners: [] } });
  });

  it("updates both kinds of metadata of a field when both changed", () => {
    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: { description: description({ own: NOT_SET, target: NOT_SET }) },
      submittedValues: { description: description({ own: SECURED, target: OWNED }) },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      description: { owners: [{ id: "group-security" }], sources: [{ id: "pool-1" }] },
      node_metadata: {
        target_field_owners: [{ field: "description", owners: [{ id: "group-netops" }] }],
        target_field_sources: [{ field: "description", sources: [{ id: "repo-1" }] }],
      },
    });
  });

  it("clears a field's own owners with null and its own sources with an empty list", () => {
    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: { description: description({ own: SECURED, target: OWNED }) },
      submittedValues: { description: description({ own: NOT_SET, target: OWNED }) },
    });

    // THEN
    expect(mutationData).toStrictEqual({ description: { owners: null, sources: [] } });
  });

  it("clears the owners a profile gives to a field with null and the sources it gives with an empty list", () => {
    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: { description: description({ own: SECURED, target: OWNED }) },
      submittedValues: { description: description({ own: SECURED, target: NOT_SET }) },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      node_metadata: {
        target_field_owners: [{ field: "description", owners: null }],
        target_field_sources: [{ field: "description", sources: [] }],
      },
    });
  });

  it("updates both kinds of metadata of a relationship without its peers", () => {
    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: {
        tags: {
          source: { type: "user" },
          value: [TAG],
          metadata: { own: NOT_SET, target: NOT_SET },
        },
      },
      submittedValues: {
        tags: {
          source: { type: "user" },
          value: [TAG],
          metadata: { own: NO_OWNER, target: OWNED },
        },
      },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      tags: { owners: [] },
      node_metadata: {
        target_field_owners: [{ field: "tags", owners: [{ id: "group-netops" }] }],
        target_field_sources: [{ field: "tags", sources: [{ id: "repo-1" }] }],
      },
    });
  });

  it.each([PROFILE_SCHEMA, TEMPLATE_SCHEMA])(
    "applies independent owner and source decisions to $kind target metadata",
    (objectSchema) => {
      const data = getUpdateObjectPayload({
        objectSchema,
        initialValues: { description: description({ own: NOT_SET, target: NOT_SET }) },
        submittedValues: { description: description({ own: NOT_SET, target: OWNED }) },
        metadataPermissions: {
          owners: { isAllowed: true },
          sources: { isAllowed: false, message: "Denied" },
        },
        targetLineageMetadata: { initial: NOT_SET, submitted: OWNED },
      });
      expect(data).toStrictEqual({
        node_metadata: {
          target_owners: [{ id: "group-netops" }],
          target_field_owners: [{ field: "description", owners: [{ id: "group-netops" }] }],
        },
      });
    }
  );

  it("updates nothing when no metadata of a template changed", () => {
    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: TEMPLATE_SCHEMA,
      initialValues: { description: description({ own: SECURED, target: OWNED }) },
      submittedValues: { description: description({ own: SECURED, target: OWNED }) },
      objectLineageMetadata: { initial: OWNED, submitted: OWNED },
      targetLineageMetadata: { initial: NO_OWNER, submitted: NO_OWNER },
    });

    // THEN
    expect(mutationData).toStrictEqual({});
  });

  it("updates a profile's own field metadata on the field when the form holds nothing the profile gives", () => {
    // WHEN
    const mutationData = getUpdateObjectPayload({
      objectSchema: PROFILE_SCHEMA,
      initialValues: { description: description({ own: NOT_SET }) },
      submittedValues: { description: description({ own: OWNED }) },
    });

    // THEN
    expect(mutationData).toStrictEqual({
      description: { owners: [{ id: "group-netops" }], sources: [{ id: "repo-1" }] },
    });
  });
});

describe("getBulkUpdateObjectPayload", () => {
  const NETOPS: NodeCore = {
    id: "group-netops",
    display_label: "NetOps",
    __typename: "CoreAccountGroup",
  };
  const CRM: NodeCore = { id: "account-crm", display_label: "CRM", __typename: "CoreAccount" };
  const SITE: NodeCore = { id: "site-1", display_label: "atl1", __typename: "LocationSite" };
  const TAG: NodeCore = { id: "tag-1", display_label: "red", __typename: "BuiltinTag" };
  const ADD_TAGS = `${RELATIONSHIP_BULK_ADD_PREFIX}tags`;
  const REMOVE_TAGS = `${RELATIONSHIP_BULK_REMOVE_PREFIX}tags`;

  const LEAVE_UNCHANGED = { operation: "leave-unchanged" } as const;
  const UNCHANGED: FormBulkLineageMetadataValue = {
    owners: LEAVE_UNCHANGED,
    sources: LEAVE_UNCHANGED,
  };
  const setOwners = (owners: FormOwnersValue): BulkEdit<FormOwnersValue> => ({
    operation: "set",
    value: owners,
  });
  const INHERIT = setOwners({ status: "not-set" });
  const NO_OWNER = setOwners({ status: "no-owner" });
  const OWNED_BY_NETOPS = setOwners({
    status: "has-owners",
    owners: { nodes: [NETOPS], deletedIds: [] },
  });
  const NO_SOURCE: FormBulkLineageMetadataValue["sources"] = {
    operation: "set",
    value: { nodes: [], deletedIds: [] },
  };
  const SOURCED_BY_CRM: FormBulkLineageMetadataValue["sources"] = {
    operation: "set",
    value: { nodes: [CRM], deletedIds: [] },
  };

  const DEVICE_SCHEMA = schemaWith({
    attributes: [
      generateAttributeSchema({ name: "description", kind: "Text", optional: true }),
      generateAttributeSchema({ name: "status", kind: "Text", optional: false }),
    ],
    relationships: [
      generateRelationshipSchema({ name: "site", cardinality: "one" }),
      generateRelationshipSchema({ name: "tags", cardinality: "many" }),
    ],
  });

  const UNCHANGED_FIELDS: Record<string, FormFieldValue> = {
    description: { source: null, value: null },
    status: { source: null, value: null },
    site: { source: null, value: null },
    [ADD_TAGS]: { source: null, value: null },
    [REMOVE_TAGS]: { source: null, value: null },
  };

  const bulkLineageMetadata = (
    metadata: Partial<FormBulkLineageMetadata> = {}
  ): FormBulkLineageMetadata => ({
    object: UNCHANGED,
    fields: {
      description: { own: UNCHANGED },
      status: { own: UNCHANGED },
      site: { own: UNCHANGED },
      tags: { own: UNCHANGED },
    },
    ...metadata,
  });

  const devicePayload = ({
    submittedValues = {},
    metadata,
  }: {
    submittedValues?: Record<string, FormFieldValue>;
    metadata: FormBulkLineageMetadata;
  }) =>
    getBulkUpdateObjectPayload({
      objectSchema: DEVICE_SCHEMA,
      initialValues: UNCHANGED_FIELDS,
      submittedValues: { ...UNCHANGED_FIELDS, ...submittedValues },
      bulkLineageMetadata: metadata,
    });

  describe("objects", () => {
    it("sends nothing when every value and all metadata are left unchanged", () => {
      // WHEN
      const mutationData = devicePayload({ metadata: bulkLineageMetadata() });

      // THEN
      expect(mutationData).toStrictEqual({});
    });

    it("keeps sending the values alone when the form holds no metadata", () => {
      // WHEN
      const mutationData = getBulkUpdateObjectPayload({
        objectSchema: DEVICE_SCHEMA,
        initialValues: UNCHANGED_FIELDS,
        submittedValues: {
          ...UNCHANGED_FIELDS,
          description: { source: { type: "user" }, value: "New description" },
        },
      });

      // THEN
      expect(mutationData).toStrictEqual({ description: { value: "New description" } });
    });

    it.each([
      ["inherit their owners", INHERIT, null],
      ["have no owner", NO_OWNER, []],
      ["have the owners set", OWNED_BY_NETOPS, [{ id: "group-netops" }]],
    ])("makes every selected object %s, leaving their sources unchanged", (_, owners, payload) => {
      // GIVEN
      const metadata = bulkLineageMetadata({ object: { owners, sources: LEAVE_UNCHANGED } });

      // WHEN
      const mutationData = devicePayload({ metadata });

      // THEN
      expect(mutationData).toStrictEqual({ node_metadata: { owners: payload } });
    });

    it.each([
      ["no source", NO_SOURCE, []],
      ["the sources set", SOURCED_BY_CRM, [{ id: "account-crm" }]],
    ])("gives every selected object %s, leaving their owners unchanged", (_, sources, payload) => {
      // GIVEN
      const metadata = bulkLineageMetadata({ object: { owners: LEAVE_UNCHANGED, sources } });

      // WHEN
      const mutationData = devicePayload({ metadata });

      // THEN
      expect(mutationData).toStrictEqual({ node_metadata: { sources: payload } });
    });
  });

  describe("attributes", () => {
    it.each([
      ["inherit its owners", INHERIT, null],
      ["have no owner", NO_OWNER, []],
      ["have the owners set", OWNED_BY_NETOPS, [{ id: "group-netops" }]],
    ])("makes an attribute %s without changing its value", (_, owners, payload) => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { description: { own: { owners, sources: LEAVE_UNCHANGED } } },
      });

      // WHEN
      const mutationData = devicePayload({ metadata });

      // THEN
      expect(mutationData).toStrictEqual({ description: { owners: payload } });
    });

    it.each([
      ["no source", NO_SOURCE, []],
      ["the sources set", SOURCED_BY_CRM, [{ id: "account-crm" }]],
    ])("gives an attribute %s without changing its value", (_, sources, payload) => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { description: { own: { owners: LEAVE_UNCHANGED, sources } } },
      });

      // WHEN
      const mutationData = devicePayload({ metadata });

      // THEN
      expect(mutationData).toStrictEqual({ description: { sources: payload } });
    });

    it("sends a new value and the owners of an attribute in one input", () => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { description: { own: { owners: OWNED_BY_NETOPS, sources: SOURCED_BY_CRM } } },
      });

      // WHEN
      const mutationData = devicePayload({
        submittedValues: { description: { source: { type: "user" }, value: "New description" } },
        metadata,
      });

      // THEN
      expect(mutationData).toStrictEqual({
        description: {
          value: "New description",
          owners: [{ id: "group-netops" }],
          sources: [{ id: "account-crm" }],
        },
      });
    });

    it("sends the owners of a required attribute without a value", () => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { status: { own: { owners: NO_OWNER, sources: LEAVE_UNCHANGED } } },
      });

      // WHEN
      const mutationData = devicePayload({ metadata });

      // THEN
      expect(mutationData).toStrictEqual({ status: { owners: [] } });
    });

    it("sends the owners of an attribute emptied on every selected object with the empty value", () => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { description: { own: { owners: INHERIT, sources: NO_SOURCE } } },
      });

      // WHEN
      const mutationData = devicePayload({
        submittedValues: { description: { source: { type: "user" }, value: null } },
        metadata,
      });

      // THEN
      expect(mutationData).toStrictEqual({
        description: { value: null, owners: null, sources: [] },
      });
    });
  });

  describe("relationships", () => {
    it("sends the owners of a relationship of one peer without its peer", () => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { site: { own: { owners: OWNED_BY_NETOPS, sources: NO_SOURCE } } },
      });

      // WHEN
      const mutationData = devicePayload({ metadata });

      // THEN
      expect(mutationData).toStrictEqual({
        site: { owners: [{ id: "group-netops" }], sources: [] },
      });
    });

    it("sends a new peer and the owners of a relationship of one peer in one input", () => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { site: { own: { owners: INHERIT, sources: LEAVE_UNCHANGED } } },
      });

      // WHEN
      const mutationData = devicePayload({
        submittedValues: { site: { source: { type: "user" }, value: SITE } },
        metadata,
      });

      // THEN
      expect(mutationData).toStrictEqual({ site: { peer: { id: "site-1" }, owners: null } });
    });

    it("sends the owners of a relationship of many peers without its peers", () => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { tags: { own: { owners: NO_OWNER, sources: SOURCED_BY_CRM } } },
      });

      // WHEN
      const mutationData = devicePayload({ metadata });

      // THEN
      expect(mutationData).toStrictEqual({
        tags: { owners: [], sources: [{ id: "account-crm" }] },
      });
    });

    it("adds peers apart from the owners of a relationship of many peers", () => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { tags: { own: { owners: OWNED_BY_NETOPS, sources: LEAVE_UNCHANGED } } },
      });

      // WHEN
      const mutationData = devicePayload({
        submittedValues: { [ADD_TAGS]: { source: { type: "user" }, value: [TAG] } },
        metadata,
      });

      // THEN
      expect(mutationData).toStrictEqual({
        [ADD_TAGS]: [{ id: "tag-1" }],
        tags: { owners: [{ id: "group-netops" }] },
      });
    });

    it("removes every peer and sets the owners of a relationship of many peers in one input", () => {
      // GIVEN
      const metadata = bulkLineageMetadata({
        fields: { tags: { own: { owners: OWNED_BY_NETOPS, sources: LEAVE_UNCHANGED } } },
      });

      // WHEN
      const mutationData = devicePayload({
        submittedValues: { [REMOVE_TAGS]: { source: { type: "user" }, value: null } },
        metadata,
      });

      // THEN
      expect(mutationData).toStrictEqual({
        tags: { peers: [], owners: [{ id: "group-netops" }] },
      });
    });
  });

  describe("profiles and object templates", () => {
    const PROFILE_SCHEMA = generateProfileSchema({
      attributes: [
        generateAttributeSchema({ name: "profile_priority", kind: "Number" }),
        generateAttributeSchema({ name: "description", kind: "Text" }),
      ],
      relationships: [generateRelationshipSchema({ name: "tags", cardinality: "many" })],
    });

    const TEMPLATE_SCHEMA = generateTemplateSchema({
      attributes: [generateAttributeSchema({ name: "description", kind: "Text" })],
      relationships: [generateRelationshipSchema({ name: "site", cardinality: "one" })],
    });

    const profileMetadata = (
      metadata: Partial<FormBulkLineageMetadata> = {}
    ): FormBulkLineageMetadata => ({
      object: UNCHANGED,
      target: UNCHANGED,
      fields: {
        description: { own: UNCHANGED, target: UNCHANGED },
        tags: { own: UNCHANGED, target: UNCHANGED },
      },
      ...metadata,
    });

    const profilePayload = (metadata: FormBulkLineageMetadata) =>
      getBulkUpdateObjectPayload({
        objectSchema: PROFILE_SCHEMA,
        initialValues: { description: { source: null, value: null } },
        submittedValues: { description: { source: null, value: null } },
        bulkLineageMetadata: metadata,
      });

    it("sends nothing when a profile's own metadata and what it gives are left unchanged", () => {
      // WHEN
      const mutationData = profilePayload(profileMetadata());

      // THEN
      expect(mutationData).toStrictEqual({});
    });

    it("sets the owners and sources of the selected profiles themselves", () => {
      // GIVEN
      const metadata = profileMetadata({
        object: { owners: setOwners({ status: "not-set" }), sources: SOURCED_BY_CRM },
      });

      // WHEN
      const mutationData = profilePayload(metadata);

      // THEN
      expect(mutationData).toStrictEqual({
        node_metadata: { owners: null, sources: [{ id: "account-crm" }] },
      });
    });

    it.each([
      ["gives nothing", INHERIT, null],
      ["gives no owner", NO_OWNER, []],
      ["gives the owners set", OWNED_BY_NETOPS, [{ id: "group-netops" }]],
    ])("makes every selected profile %s to its objects", (_, owners, payload) => {
      // GIVEN
      const metadata = profileMetadata({ target: { owners, sources: LEAVE_UNCHANGED } });

      // WHEN
      const mutationData = profilePayload(metadata);

      // THEN
      expect(mutationData).toStrictEqual({ node_metadata: { target_owners: payload } });
    });

    it.each([
      ["no source", NO_SOURCE, []],
      ["the sources set", SOURCED_BY_CRM, [{ id: "account-crm" }]],
    ])("makes every selected profile give %s to its objects", (_, sources, payload) => {
      // GIVEN
      const metadata = profileMetadata({ target: { owners: LEAVE_UNCHANGED, sources } });

      // WHEN
      const mutationData = profilePayload(metadata);

      // THEN
      expect(mutationData).toStrictEqual({ node_metadata: { target_sources: payload } });
    });

    it.each([
      ["gives nothing", INHERIT, null],
      ["gives no owner", NO_OWNER, []],
      ["gives the owners set", OWNED_BY_NETOPS, [{ id: "group-netops" }]],
    ])("makes every selected profile %s to a field of its objects", (_, owners, payload) => {
      // GIVEN
      const metadata = profileMetadata({
        fields: { description: { own: UNCHANGED, target: { owners, sources: LEAVE_UNCHANGED } } },
      });

      // WHEN
      const mutationData = profilePayload(metadata);

      // THEN
      expect(mutationData).toStrictEqual({
        node_metadata: { target_field_owners: [{ field: "description", owners: payload }] },
      });
    });

    it.each([
      ["no source", NO_SOURCE, []],
      ["the sources set", SOURCED_BY_CRM, [{ id: "account-crm" }]],
    ])("makes every selected profile give %s to a field of its objects", (_, sources, payload) => {
      // GIVEN
      const metadata = profileMetadata({
        fields: { description: { own: UNCHANGED, target: { owners: LEAVE_UNCHANGED, sources } } },
      });

      // WHEN
      const mutationData = profilePayload(metadata);

      // THEN
      expect(mutationData).toStrictEqual({
        node_metadata: { target_field_sources: [{ field: "description", sources: payload }] },
      });
    });

    it("keeps a field's own metadata in its input and what the profile gives to it in the node metadata", () => {
      // GIVEN
      const metadata = profileMetadata({
        fields: {
          description: {
            own: { owners: INHERIT, sources: LEAVE_UNCHANGED },
            target: { owners: OWNED_BY_NETOPS, sources: NO_SOURCE },
          },
          tags: {
            own: { owners: NO_OWNER, sources: LEAVE_UNCHANGED },
            target: { owners: LEAVE_UNCHANGED, sources: SOURCED_BY_CRM },
          },
        },
      });

      // WHEN
      const mutationData = profilePayload(metadata);

      // THEN
      expect(mutationData).toStrictEqual({
        description: { owners: null },
        tags: { owners: [] },
        node_metadata: {
          target_field_owners: [{ field: "description", owners: [{ id: "group-netops" }] }],
          target_field_sources: [
            { field: "description", sources: [] },
            { field: "tags", sources: [{ id: "account-crm" }] },
          ],
        },
      });
    });

    it("sends the template's own metadata of a relationship and what it gives to it apart", () => {
      // GIVEN
      const metadata: FormBulkLineageMetadata = {
        object: { owners: NO_OWNER, sources: LEAVE_UNCHANGED },
        target: { owners: LEAVE_UNCHANGED, sources: NO_SOURCE },
        fields: {
          site: {
            own: { owners: OWNED_BY_NETOPS, sources: LEAVE_UNCHANGED },
            target: { owners: INHERIT, sources: LEAVE_UNCHANGED },
          },
        },
      };

      // WHEN
      const mutationData = getBulkUpdateObjectPayload({
        objectSchema: TEMPLATE_SCHEMA,
        initialValues: { site: { source: null, value: null } },
        submittedValues: { site: { source: { type: "user" }, value: SITE } },
        bulkLineageMetadata: metadata,
      });

      // THEN
      expect(mutationData).toStrictEqual({
        site: { peer: { id: "site-1" }, owners: [{ id: "group-netops" }] },
        node_metadata: {
          owners: [],
          target_sources: [],
          target_field_owners: [{ field: "site", owners: null }],
        },
      });
    });
  });
});
