import { describe, expect, it } from "vitest";

import {
  RELATIONSHIP_BULK_ADD_PREFIX,
  RELATIONSHIP_BULK_REMOVE_PREFIX,
} from "@/shared/components/form/constants";
import type {
  AttributeValueFromPool,
  AttributeValueFromProfile,
  DynamicFieldProps,
  FormAttributeValue,
  FormFieldValue,
  FormMetadataValue,
  FormRelationshipValue,
  RelationshipValueFromPool,
} from "@/shared/components/form/type";
import {
  getCreateObjectPayload,
  getFieldsFromSchema,
  getPoolAllocationPayload,
  getUpdateObjectPayload,
  type PayloadField,
} from "@/shared/components/form/utils/mutations/object-payload";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";

import { buildFormField } from "../../../../../../tests/fake/form";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";

describe("getCreateObjectPayload", () => {
  it("returns empty if there is no fields in form", () => {
    const fields: Array<DynamicFieldProps> = [];
    const formData: Record<string, FormFieldValue> = {};

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({});
  });

  it("returns empty if form data is empty", () => {
    const fields: Array<DynamicFieldProps> = [buildFormField()];
    const formData: Record<string, FormFieldValue> = {};

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({});
  });

  it("keeps items if value is null and it's from the user", () => {
    const fields: Array<DynamicFieldProps> = [buildFormField({ name: "field1" })];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: null },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { value: null },
    });
  });

  it("removes items if value is from schema's default value", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        defaultValue: {
          source: { type: "schema" },
          value: "value1",
        },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: {
        source: { type: "schema" },
        value: "value1",
      },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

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

    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        type: "Text",
        defaultValue: profileFieldValue,
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: profileFieldValue,
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({});
  });

  it("keeps attribute value if it's from user input", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        type: "Text",
        defaultValue: {
          source: {
            type: "profile",
            kind: "FakeProfileKind",
            id: "profile-id",
            label: "Profile 1",
          },
          value: "value1",
        },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: {
        source: { type: "user" },
        value: "value2",
      },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { value: "value2" },
    });
  });

  it("keeps relationship with cardinality one's value if it's from user input", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "relationship1",
        type: "relationship",
        defaultValue: {
          source: { type: "schema" },
          value: null,
        },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
      relationship1: {
        source: { type: "user" },
        value: {
          id: "relationship-id",
          display_label: "Relationship 1",
          __typename: "relationship",
        },
      },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      relationship1: { peer: { id: "relationship-id" } },
    });
  });

  it("keeps relationship with cardinality one's value if it's from pool", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "relationship1",
        type: "relationship",
        defaultValue: {
          source: { type: "schema" },
          value: null,
        },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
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

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      relationship1: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  it("includes the requested prefixlen on a direct from-pool relationship", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "IpamIPAddress" },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id", prefixLength: 32 } },
      },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id", prefixlen: 32 } } },
    });
  });

  it("omits prefixlen on a direct from-pool relationship when not set", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "IpamIPAddress" },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id" } },
      },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  it("includes the chosen allocated kind as address_type on a direct from-pool relationship", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "BuiltinIPAddress" },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
      },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id", address_type: "IpamIPAddress" } } },
    });
  });

  it("includes the chosen allocated kind as prefix_type for an IP prefix pool", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "prefix",
        type: "relationship",
        pool: { kind: "CoreIPPrefixPool", defaultAllocatedObjectKind: "BuiltinIPPrefix" },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
      prefix: {
        source: { type: "pool", label: "Supernet pool", id: "pool-id", kind: "CoreIPPrefixPool" },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPPrefix", prefixLength: 26 } },
      },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      prefix: { peer: { from_pool: { id: "pool-id", size: 26, prefix_type: "IpamIPPrefix" } } },
    });
  });

  it("omits the allocated kind on a direct from-pool relationship when none was chosen", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "BuiltinIPAddress" },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id" } },
      },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  describe("Number attribute served by a number pool", () => {
    const numberPoolField = buildFormField({
      name: "vlan_id",
      type: "Number",
      pool: { kind: "CoreNumberPool", defaultAllocatedObjectKind: "TestDevice" },
    });

    it("sends only the typed number when no pool is picked", () => {
      const formData: Record<string, FormFieldValue> = {
        vlan_id: { source: { type: "user" }, value: 42 },
      };

      const mutationData = getCreateObjectPayload({ fields: [numberPoolField], formData });

      expect(mutationData).to.deep.equal({ vlan_id: { value: 42 } });
    });

    it("asks the picked pool for its next free number when no number is typed", () => {
      const formData: Record<string, FormAttributeValue> = {
        vlan_id: {
          source: { type: "pool", label: "VLAN ids pool", id: "pool-b", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-b" } },
        },
      };

      const mutationData = getCreateObjectPayload({ fields: [numberPoolField], formData });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: null, from_pool: { id: "pool-b" } },
      });
    });

    it("asks for the next free number when the number input was cleared", () => {
      const formData: Record<string, FormAttributeValue> = {
        vlan_id: {
          source: { type: "pool", label: "VLAN ids pool", id: "pool-b", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-b", number: null } },
        },
      };

      const mutationData = getCreateObjectPayload({ fields: [numberPoolField], formData });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: null, from_pool: { id: "pool-b" } },
      });
    });

    it("sends the typed number with the picked pool so the pool records it", () => {
      const formData: Record<string, FormAttributeValue> = {
        vlan_id: {
          source: { type: "pool", label: "VLAN ids pool", id: "pool-b", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-b", number: 42 } },
        },
      };

      const mutationData = getCreateObjectPayload({ fields: [numberPoolField], formData });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: 42, from_pool: { id: "pool-b" } },
      });
    });

    it("sends a typed 0 rather than treating it as empty", () => {
      const formData: Record<string, FormAttributeValue> = {
        vlan_id: {
          source: { type: "pool", label: "VLAN ids pool", id: "pool-b", kind: "CoreNumberPool" },
          value: { from_pool: { id: "pool-b", number: 0 } },
        },
      };

      const mutationData = getCreateObjectPayload({ fields: [numberPoolField], formData });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: 0, from_pool: { id: "pool-b" } },
      });
    });

    it("sends nothing after the pool tab was visited and left without picking", () => {
      const formData: Record<string, FormFieldValue> = {
        vlan_id: { source: null, value: null },
      };

      const mutationData = getCreateObjectPayload({ fields: [numberPoolField], formData });

      expect(mutationData).to.deep.equal({});
    });
  });

  describe("Resource pool from-pool relationship", () => {
    it("sends only the pool id on the _from_resource_pool field, since its peer is the pool kind (dropping the allocated kind)", () => {
      // `<rel>_from_resource_pool` is a plain RelatedNodeInput: sending `address_type` there is rejected before any resolver runs.
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "BuiltinIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "pool", label: "test pool", id: "pool-id", kind: "CoreIPAddressPool" },
          value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
        },
      };

      const mutationData = getCreateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("sends only the pool id on the _from_resource_pool field, since its peer is the pool kind (dropping the prefix length)", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "InfraIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "pool", label: "test pool", id: "pool-id", kind: "CoreIPAddressPool" },
          value: { from_pool: { id: "pool-id", prefixLength: 24 } },
        },
      };

      const mutationData = getCreateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("splits pool value to from-pool relationship when fromPoolRelationshipName is set", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "InfraIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormRelationshipValue> = {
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

      const mutationData = getCreateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("splits number attribute pool value to from-pool relationship", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "weight",
          type: "Number",
          pool: {
            kind: "CoreNumberPool",
            defaultAllocatedObjectKind: "TestTemplate",
            fromPoolRelationshipName: "weight_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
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

      const mutationData = getCreateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        weight_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("only sends direct value when user selects a direct value", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "InfraIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: {
            id: "ip-id",
            display_label: "10.0.0.1",
            __typename: "InfraIPAddress",
          },
        },
      };

      const mutationData = getCreateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: { id: "ip-id" } },
      });
    });

    it("excludes pool value when it comes from template", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "InfraIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormRelationshipValue> = {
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
        fields,
        formData,
        objectTemplateId: "template-id",
      });

      expect(mutationData).to.deep.equal({
        object_template: { peer: { id: "template-id" } },
      });
    });

    it("includes pool value when user selects pool manually", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "InfraIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormRelationshipValue> = {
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
        fields,
        formData,
        objectTemplateId: "template-id",
      });

      expect(mutationData).to.deep.equal({
        object_template: { peer: { id: "template-id" } },
        ip_address_from_resource_pool: { peer: { id: "user-pool-id" } },
      });
    });

    it("leaves out a relationship that the user cleared, since a new object has no peers to remove", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "InfraIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: null,
        },
      };

      const mutationData = getCreateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({});
    });
  });

  it("keeps relationship with cardinality many's value if it's from user input", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "relationship1",
        type: "relationship",
        relationship: generateRelationshipSchema({ cardinality: "many" }),
        defaultValue: {
          source: { type: "schema" },
          value: null,
        },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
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

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      relationship1: { peers: [{ id: "relationship-id" }] },
    });
  });

  it("set value as null if value is an empty string", () => {
    const fields: Array<DynamicFieldProps> = [buildFormField({ name: "field1" })];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "" },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { value: null },
    });
  });

  it("keeps items if value is 0", () => {
    const fields: Array<DynamicFieldProps> = [buildFormField({ name: "field1" })];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: 0 },
    };

    const mutationData = getCreateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { value: 0 },
    });
  });

  it("does not include field whose source is template", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({ name: "field1" }),
      buildFormField({ name: "field2" }),
    ];
    const formData: Record<string, FormFieldValue> = {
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
      fields,
      formData,
      objectTemplateId: "template-id",
    });

    expect(mutationData).to.deep.equal({
      object_template: { peer: { id: "template-id" } },
      field2: { value: 0 },
    });
  });

  it("includes object_template in mutation data even with no template fields", () => {
    const fields: Array<DynamicFieldProps> = [buildFormField({ name: "field1" })];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "value1" },
    };

    const mutationData = getCreateObjectPayload({
      fields,
      formData,
      objectTemplateId: "template-id",
    });

    expect(mutationData).to.deep.equal({
      field1: { value: "value1" },
      object_template: { peer: { id: "template-id" } },
    });
  });

  describe("Attribute of kind list", () => {
    it("set correctly attribute of kind list when value is from schema", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "listField",
          type: "List",
          defaultValue: { source: { type: "schema" }, value: ["item1"] },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
        listField: { source: { type: "schema" }, value: ["item1"] },
      };

      const mutationData = getCreateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({});
    });

    it("set correctly attribute of kind list when value is from user", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "listField",
          type: "List",
          defaultValue: { source: null, value: null },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
        listField: { source: { type: "user" }, value: ["item2", "item3"] },
      };

      const mutationData = getCreateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        listField: { value: ["item2", "item3"] },
      });
    });

    it("set correctly attribute field if value is from user and is an empty array", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "listField",
          type: "List",
          defaultValue: { source: { type: "schema" }, value: ["item1"] },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
        listField: { source: { type: "user" }, value: [] },
      };

      const mutationData = getCreateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        listField: { value: [] },
      });
    });
  });
});

describe("getUpdateObjectPayload", () => {
  it("returns empty if there is no fields in form", () => {
    const fields: Array<DynamicFieldProps> = [];
    const formData: Record<string, FormAttributeValue> = {};

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({});
  });

  it("keeps value if it's from the user", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        defaultValue: { source: { type: "user" }, value: "old-value" },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "test-value" },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { value: "test-value" },
    });
  });

  it("clears a list attribute with an empty list, since the backend ignores a null attribute", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        defaultValue: { source: { type: "user" }, value: ["test"] },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: [] },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { value: [] },
    });
  });

  it("set value to null if it's from the user and is an empty string", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        defaultValue: { source: { type: "user" }, value: "old-value" },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "" },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { value: null },
    });
  });

  it("set attribute to null if it's from the user and value is null", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        defaultValue: { source: { type: "user" }, value: "old-value" },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: null },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { value: null },
    });
  });

  it("set relationship to null if it's from the user and value is null", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "relationship1",
        type: "relationship",
        defaultValue: {
          source: { type: "schema" },
          value: null,
        },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
      relationship1: { source: { type: "user" }, value: null },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      relationship1: { peer: null },
    });
  });

  it("removes field if value and source are not updated", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        defaultValue: { source: { type: "user" }, value: "old-value" },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "old-value" },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({});
  });

  it("keeps field if source is updated", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        defaultValue: { source: { type: "schema" }, value: "value1" },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "user" }, value: "value1" },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { value: "value1" },
    });
  });

  it("keeps field if source change from user to pool", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        type: "relationship",
        defaultValue: {
          source: { type: "user" },
          value: { id: "value1", display_label: "value1", __typename: "FakeResource" },
        },
      }),
    ];
    const formData: Record<string, RelationshipValueFromPool> = {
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

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  it("includes the requested prefixlen on a direct from-pool relationship", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        defaultValue: { source: { type: "user" }, value: null },
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "IpamIPAddress" },
      }),
    ];
    const formData: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id", prefixLength: 24 } },
      },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id", prefixlen: 24 } } },
    });
  });

  it("omits prefixlen on a direct from-pool relationship when none was entered", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        defaultValue: { source: { type: "user" }, value: null },
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "IpamIPAddress" },
      }),
    ];
    // The nested prefix-length field registers an undefined value when untouched;
    // it must not be serialized as `prefixlen: undefined` (invalid GraphQL).
    const formData: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id", prefixLength: undefined } },
      },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  it("skips the update when the same pool is reselected, even with a different prefixlen", () => {
    // Allocation is idempotent on the reservation identifier, so re-selecting the
    // same pool cannot change an existing allocation's mask — it is a no-op.
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        defaultValue: {
          source: {
            type: "pool",
            label: "Loopbacks pool",
            id: "pool-id",
            kind: "CoreIPAddressPool",
          },
          value: { from_pool: { id: "pool-id", prefixLength: 32 } },
        },
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "IpamIPAddress" },
      }),
    ];
    const formData: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id", prefixLength: 28 } },
      },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({});
  });

  it("skips the update when the same pool is reselected with the kind it already allocated", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        defaultValue: {
          source: {
            type: "pool",
            label: "Loopbacks pool",
            id: "pool-id",
            kind: "CoreIPAddressPool",
          },
          value: { id: "addr-1", display_label: "10.0.0.31/24", __typename: "IpamIPAddress" },
        },
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "BuiltinIPAddress" },
      }),
    ];
    const formData: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
      },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({});
  });

  it("sends the update when the same pool is reselected with a different allocated kind", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        defaultValue: {
          source: {
            type: "pool",
            label: "Loopbacks pool",
            id: "pool-id",
            kind: "CoreIPAddressPool",
          },
          value: { id: "addr-1", display_label: "10.0.0.31/24", __typename: "IpamIPAddress" },
        },
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "BuiltinIPAddress" },
      }),
    ];
    const formData: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id", allocatedKind: "InfraIPAddress" } },
      },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).toEqual({
      primary_address: { peer: { from_pool: { id: "pool-id", address_type: "InfraIPAddress" } } },
    });
  });

  it("includes the chosen allocated kind as address_type on a direct from-pool relationship", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        defaultValue: { source: { type: "user" }, value: null },
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "BuiltinIPAddress" },
      }),
    ];
    const formData: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
      },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id", address_type: "IpamIPAddress" } } },
    });
  });

  it("includes the chosen allocated kind as prefix_type for an IP prefix pool", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "prefix",
        type: "relationship",
        defaultValue: { source: { type: "user" }, value: null },
        pool: { kind: "CoreIPPrefixPool", defaultAllocatedObjectKind: "BuiltinIPPrefix" },
      }),
    ];
    const formData: Record<string, RelationshipValueFromPool> = {
      prefix: {
        source: { type: "pool", label: "Supernet pool", id: "pool-id", kind: "CoreIPPrefixPool" },
        value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPPrefix", prefixLength: 26 } },
      },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      prefix: { peer: { from_pool: { id: "pool-id", size: 26, prefix_type: "IpamIPPrefix" } } },
    });
  });

  it("omits the allocated kind on a direct from-pool relationship when none was chosen", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "primary_address",
        type: "relationship",
        defaultValue: { source: { type: "user" }, value: null },
        pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "BuiltinIPAddress" },
      }),
    ];
    const formData: Record<string, RelationshipValueFromPool> = {
      primary_address: {
        source: { type: "pool", label: "Loopbacks pool", id: "pool-id", kind: "CoreIPAddressPool" },
        value: { from_pool: { id: "pool-id", allocatedKind: undefined } },
      },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      primary_address: { peer: { from_pool: { id: "pool-id" } } },
    });
  });

  describe("Number attribute served by a number pool", () => {
    it("sends only the typed number when no pool tracks it", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "vlan_id",
          type: "Number",
          pool: { kind: "CoreNumberPool", defaultAllocatedObjectKind: "TestDevice" },
          defaultValue: { source: { type: "user" }, value: 10 },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
        vlan_id: { source: { type: "user" }, value: 42 },
      };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({ vlan_id: { value: 42 } });
    });

    const numberPoolField = (defaultValue: FormAttributeValue) =>
      buildFormField({
        name: "vlan_id",
        type: "Number",
        pool: { kind: "CoreNumberPool", defaultAllocatedObjectKind: "TestDevice" },
        defaultValue,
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
        defaultValue: untrackedDefault,
        formValue: fromNumberPool("pool-b", 10),
        expected: { vlan_id: { value: 10, from_pool: { id: "pool-b" } } },
      },
      {
        title:
          "asks the picked pool for its next number when no pool tracks it and the number is emptied",
        defaultValue: untrackedDefault,
        formValue: fromNumberPool("pool-b", null),
        expected: { vlan_id: { value: null, from_pool: { id: "pool-b" } } },
      },
      {
        title: "sends nothing when the tracked number and its pool are left unchanged",
        defaultValue: trackedDefault,
        formValue: fromNumberPool("pool-p", 10),
        expected: {},
      },
      {
        title: "sends the new number with the same pool when the tracked number changes",
        defaultValue: trackedDefault,
        formValue: fromNumberPool("pool-p", 42),
        expected: { vlan_id: { value: 42, from_pool: { id: "pool-p" } } },
      },
      {
        title: "sends an empty number with the same pool when the tracked number is emptied",
        defaultValue: trackedDefault,
        formValue: fromNumberPool("pool-p", null),
        expected: { vlan_id: { value: null, from_pool: { id: "pool-p" } } },
      },
      {
        title: "moves the tracked number to another pool",
        defaultValue: trackedDefault,
        formValue: fromNumberPool("pool-b", 10),
        expected: { vlan_id: { value: 10, from_pool: { id: "pool-b" } } },
      },
      {
        title: "asks another pool for its next number when the tracked number is emptied",
        defaultValue: trackedDefault,
        formValue: fromNumberPool("pool-b", null),
        expected: { vlan_id: { value: null, from_pool: { id: "pool-b" } } },
      },
      {
        title: "removes the number from its pool when a number is typed on the value tab",
        defaultValue: trackedDefault,
        formValue: { source: { type: "user" }, value: 42 } satisfies FormAttributeValue,
        expected: { vlan_id: { value: 42, from_pool: null } },
      },
      {
        title: "removes the number from its pool when the same number is typed on the value tab",
        defaultValue: trackedDefault,
        formValue: { source: { type: "user" }, value: 10 } satisfies FormAttributeValue,
        expected: { vlan_id: { value: 10, from_pool: null } },
      },
      {
        title: "removes the number from its pool when the value tab is emptied",
        defaultValue: trackedDefault,
        formValue: { source: { type: "user" }, value: null } satisfies FormAttributeValue,
        expected: { vlan_id: { value: null, from_pool: null } },
      },
      {
        title: "removes the number from its pool when it is reset to the schema default",
        defaultValue: trackedDefault,
        formValue: { source: { type: "schema" }, value: 5 } satisfies FormAttributeValue,
        expected: { vlan_id: { is_default: true, from_pool: null } },
      },
      {
        title: "resets an untracked number to the schema default without naming a pool",
        defaultValue: untrackedDefault,
        formValue: { source: { type: "schema" }, value: 5 } satisfies FormAttributeValue,
        expected: { vlan_id: { is_default: true } },
      },
      {
        title: "sends nothing when the value tab is visited and the pool default is restored",
        defaultValue: trackedDefault,
        formValue: trackedDefault,
        expected: {},
      },
    ])("$title", ({ defaultValue, formValue, expected }) => {
      const fields = [numberPoolField(defaultValue)];
      const formData: Record<string, FormAttributeValue> = { vlan_id: formValue };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal(expected);
    });

    it("clears the from-pool relationship instead of sending a null pool for a template-backed number", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "vlan_id",
          type: "Number",
          pool: {
            kind: "CoreNumberPool",
            defaultAllocatedObjectKind: "TestDevice",
            fromPoolRelationshipName: "vlan_id_from_resource_pool",
          },
          defaultValue: {
            source: { type: "pool", label: "pool P", id: "pool-p", kind: "CoreNumberPool" },
            value: { from_pool: { id: "pool-p" } },
          },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
        vlan_id: { source: { type: "user" }, value: 42 },
      };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        vlan_id: { value: 42 },
        vlan_id_from_resource_pool: { peer: null },
      });
    });
  });

  describe("Resource pool from-pool relationship", () => {
    it("sends only the pool id on the _from_resource_pool field, since its peer is the pool kind", () => {
      // That relationship is a plain RelatedNodeInput: sending either override is rejected before any resolver runs.
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          defaultValue: {
            source: { type: "user" },
            value: { id: "old-ip", display_label: "10.0.0.1", __typename: "IpamIPAddress" },
          },
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "BuiltinIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, RelationshipValueFromPool> = {
        ip_address: {
          source: { type: "pool", label: "test pool", id: "pool-id", kind: "CoreIPAddressPool" },
          value: { from_pool: { id: "pool-id", allocatedKind: "IpamIPAddress" } },
        },
      };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: null },
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("splits pool value to from-pool relationship when fromPoolRelationshipName is set", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          defaultValue: {
            source: { type: "user" },
            value: { id: "old-ip", display_label: "10.0.0.1", __typename: "InfraIPAddress" },
          },
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "InfraIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, RelationshipValueFromPool> = {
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

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: null },
        ip_address_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("sets from-pool relationship to null when user selects a direct value", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          defaultValue: {
            source: { type: "user" },
            value: { id: "old-ip", display_label: "10.0.0.1", __typename: "InfraIPAddress" },
          },
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "InfraIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: {
            id: "new-ip",
            display_label: "10.0.0.2",
            __typename: "InfraIPAddress",
          },
        },
      };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: { id: "new-ip" } },
        ip_address_from_resource_pool: { peer: null },
      });
    });

    it("splits number attribute pool value using { value: null } for the attribute", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "weight",
          type: "Number",
          defaultValue: {
            source: { type: "user" },
            value: 42,
          },
          pool: {
            kind: "CoreNumberPool",
            defaultAllocatedObjectKind: "TestTemplate",
            fromPoolRelationshipName: "weight_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, AttributeValueFromPool> = {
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

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        weight: { value: null },
        weight_from_resource_pool: { peer: { id: "pool-id" } },
      });
    });

    it("clears pool relationship when user enters a direct number value", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "weight",
          type: "Number",
          defaultValue: {
            source: {
              type: "pool",
              label: "My Pool",
              id: "pool-id",
              kind: "CoreNumberPool",
            },
            value: { from_pool: { id: "pool-id" } },
          } as unknown as FormAttributeValue,
          pool: {
            kind: "CoreNumberPool",
            defaultAllocatedObjectKind: "TestTemplate",
            fromPoolRelationshipName: "weight_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
        weight: {
          source: { type: "user" },
          value: 100,
        },
      };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        weight: { value: 100 },
        weight_from_resource_pool: { peer: null },
      });
    });

    it("clears pool relationship when user sets number attribute to null", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "weight",
          type: "Number",
          defaultValue: {
            source: {
              type: "pool",
              label: "My Pool",
              id: "pool-id",
              kind: "CoreNumberPool",
            },
            value: { from_pool: { id: "pool-id" } },
          } as unknown as FormAttributeValue,
          pool: {
            kind: "CoreNumberPool",
            defaultAllocatedObjectKind: "TestTemplate",
            fromPoolRelationshipName: "weight_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
        weight: {
          source: { type: "user" },
          value: null,
        },
      };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        weight: { value: null },
        weight_from_resource_pool: { peer: null },
      });
    });

    it("sets both to null when value is null", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "ip_address",
          type: "relationship",
          defaultValue: {
            source: { type: "user" },
            value: { id: "old-ip", display_label: "10.0.0.1", __typename: "InfraIPAddress" },
          },
          pool: {
            kind: "CoreIPAddressPool",
            defaultAllocatedObjectKind: "InfraIPAddress",
            fromPoolRelationshipName: "ip_address_from_resource_pool",
          },
        }),
      ];
      const formData: Record<string, FormRelationshipValue> = {
        ip_address: {
          source: { type: "user" },
          value: null,
        },
      };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        ip_address: { peer: null },
        ip_address_from_resource_pool: { peer: null },
      });
    });
  });

  it("set is_default: true if field if value is from profile", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        defaultValue: { source: { type: "user" }, value: "value1" },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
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

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { is_default: true },
    });
  });

  it("set is_default: true if field if value is from schema", () => {
    const fields: Array<DynamicFieldProps> = [
      buildFormField({
        name: "field1",
        defaultValue: { source: { type: "user" }, value: "value1" },
      }),
    ];
    const formData: Record<string, FormAttributeValue> = {
      field1: { source: { type: "schema" }, value: "value2" },
    };

    const mutationData = getUpdateObjectPayload({ fields, formData });

    expect(mutationData).to.deep.equal({
      field1: { is_default: true },
    });
  });

  describe("Attribute of kind list", () => {
    it("set correctly attribute of kind list when initial value is null", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "listField",
          type: "List",
          defaultValue: { source: null, value: null },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
        listField: { source: { type: "user" }, value: ["item2", "item3"] },
      };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        listField: { value: ["item2", "item3"] },
      });
    });

    it("set correctly attribute of kind list when initial has items", () => {
      const fields: Array<DynamicFieldProps> = [
        buildFormField({
          name: "listField",
          type: "List",
          defaultValue: { source: { type: "user" }, value: ["item1"] },
        }),
      ];
      const formData: Record<string, FormAttributeValue> = {
        listField: { source: { type: "user" }, value: ["item2", "item3"] },
      };

      const mutationData = getUpdateObjectPayload({ fields, formData });

      expect(mutationData).to.deep.equal({
        listField: { value: ["item2", "item3"] },
      });
    });
  });
});

describe("getUpdateObjectPayload - bulk relationship fields", () => {
  const addField = buildFormField({
    name: `${RELATIONSHIP_BULK_ADD_PREFIX}tags`,
    type: "relationship-add",
    defaultValue: { source: { type: "user" }, value: [] },
  });
  const removeField = buildFormField({
    name: `${RELATIONSHIP_BULK_REMOVE_PREFIX}tags`,
    type: "relationship-remove",
    defaultValue: { source: { type: "user" }, value: [] },
  });

  it("gives the peers to add and to remove as a list", () => {
    // GIVEN
    const formData: Record<string, FormRelationshipValue> = {
      [addField.name]: {
        source: { type: "user" },
        value: [{ id: "tag-1", display_label: "red", __typename: "BuiltinTag" }],
      },
      [removeField.name]: {
        source: { type: "user" },
        value: [{ id: "tag-2", display_label: "blue", __typename: "BuiltinTag" }],
      },
    };

    // WHEN
    const mutationData = getUpdateObjectPayload({ fields: [addField, removeField], formData });

    // THEN
    expect(mutationData).toStrictEqual({
      [addField.name]: [{ id: "tag-1" }],
      [removeField.name]: [{ id: "tag-2" }],
    });
  });

  it("asks to remove every peer when the user sets the relationship to empty", () => {
    // GIVEN
    const formData: Record<string, FormRelationshipValue> = {
      [removeField.name]: { source: { type: "user" }, value: null },
    };

    // WHEN
    const mutationData = getUpdateObjectPayload({ fields: [removeField], formData });

    // THEN
    expect(mutationData).toStrictEqual({ [removeField.name]: null });
  });
});

describe("getCreateObjectPayload - relationships filled by a template or a profile", () => {
  it("removes the peers that a template gave to a relationship the user cleared", () => {
    // GIVEN
    const fields = [
      buildFormField({
        name: "tags",
        type: "relationship",
        relationship: generateRelationshipSchema({ name: "tags", cardinality: "many" }),
        defaultValue: {
          source: { type: "template", id: "template-id", kind: "TemplateDevice", label: "Edge" },
          value: [{ id: "tag-red", display_label: "red", __typename: "BuiltinTag" }],
        },
      }),
      buildFormField({
        name: "site",
        type: "relationship",
        relationship: generateRelationshipSchema({ name: "site", cardinality: "one" }),
        defaultValue: {
          source: { type: "template", id: "template-id", kind: "TemplateDevice", label: "Edge" },
          value: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
        },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
      tags: { source: { type: "user" }, value: [] },
      site: { source: { type: "user" }, value: null },
    };

    // WHEN
    const mutationData = getCreateObjectPayload({
      fields,
      formData,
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
    const fields = [
      buildFormField({
        name: "tags",
        type: "relationship",
        relationship: generateRelationshipSchema({ name: "tags", cardinality: "many" }),
        defaultValue: {
          source: { type: "user" },
          value: [{ id: "tag-1", display_label: "red", __typename: "BuiltinTag" }],
        },
      }),
    ];
    const formData: Record<string, FormRelationshipValue> = {
      tags: { source: { type: "user" }, value: [] },
    };

    // WHEN
    const mutationData = getUpdateObjectPayload({ fields, formData });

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

  const METADATA: FormMetadataValue = {
    owners: {
      status: "has-owners",
      owners: {
        nodes: [group("group-netops"), group("group-security")],
        deletedIds: ["group-old"],
      },
    },
    sources: { nodes: [group("repo-1")], deletedIds: [] },
  };

  const attributeField = (metadata: FormMetadataValue): PayloadField => ({
    name: "description",
    type: "Text",
    defaultValue: { source: { type: "user" }, value: "edge", metadata },
  });

  const payloadFor = (metadata: FormMetadataValue, value = "edge") =>
    getUpdateObjectPayload({
      fields: [attributeField(METADATA)],
      formData: { description: { source: { type: "user" }, value, metadata } },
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
    const field: PayloadField = {
      name: "site",
      type: "relationship",
      relationship: generateRelationshipSchema({ name: "site", cardinality: "one" }),
      defaultValue: { source: { type: "user" }, value: peer, metadata: METADATA },
    };

    // WHEN
    const mutationData = getUpdateObjectPayload({
      fields: [field],
      formData: {
        site: {
          source: { type: "user" },
          value: peer,
          metadata: { ...METADATA, owners: { status: "not-set" } },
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
    const fields = [
      buildFormField({ name: "description", type: "Text" }),
      buildFormField({
        name: "site",
        type: "relationship",
        relationship: generateRelationshipSchema({ name: "site", cardinality: "one" }),
      }),
      buildFormField({
        name: "tags",
        type: "relationship",
        relationship: generateRelationshipSchema({ name: "tags", cardinality: "many" }),
      }),
    ];
    const formData: Record<string, FormFieldValue> = {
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
    const data = getPoolAllocationPayload({ fields, formData });

    // THEN
    expect(data).toStrictEqual({
      description: { value: "uplink" },
      site: { id: "site-1" },
      tags: [{ id: "tag-1" }],
    });
  });
});

describe("getPoolAllocationPayload - pool relationships", () => {
  it("gives the pool picked for a field as its ID alone, since a pool does not read relationship objects", () => {
    // GIVEN
    const fields = [
      buildFormField({
        name: "vlan_id",
        type: "Number",
        pool: {
          kind: "CoreNumberPool",
          defaultAllocatedObjectKind: "IpamIPPrefix",
          fromPoolRelationshipName: "vlan_id_from_resource_pool",
        },
      }),
    ];
    const formData: Record<string, FormFieldValue> = {
      vlan_id: {
        source: { type: "pool", label: "VLAN ids pool", id: "pool-1", kind: "CoreNumberPool" },
        value: { from_pool: { id: "pool-1" } },
      },
    };

    // WHEN
    const data = getPoolAllocationPayload({ fields, formData });

    // THEN
    expect(data).toStrictEqual({ vlan_id_from_resource_pool: { id: "pool-1" } });
  });
});

describe("getFieldsFromSchema", () => {
  it("describes each value of the form with the attribute or relationship of the same name", () => {
    // GIVEN
    const relationship = generateRelationshipSchema({ name: "members", cardinality: "many" });
    const schema = generateNodeSchema({
      attributes: [generateAttributeSchema({ name: "name", kind: "Text" })],
      relationships: [relationship],
    });
    const defaultValues: Record<string, FormFieldValue> = {
      name: { source: { type: "user" }, value: "admins" },
      members: { source: { type: "user" }, value: [] },
    };

    // WHEN
    const fields = getFieldsFromSchema({ schema, defaultValues });

    // THEN
    expect(fields).toStrictEqual([
      { name: "name", type: "Text", defaultValue: defaultValues.name },
      { name: "members", type: "relationship", relationship, defaultValue: defaultValues.members },
    ]);
  });
});
