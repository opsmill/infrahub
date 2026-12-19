import { describe, expect, it } from "vitest";

import type {
  FormAttributeValue,
  FormMetadataValue,
  FormRelationshipValue,
  PoolValue,
} from "@/shared/components/form/type";
import { updateFormFieldValue } from "@/shared/components/form/utils/updateFormFieldValue";

const NETWORK_TEAM_OWNS: FormMetadataValue = {
  owners: {
    status: "has-owners",
    owners: {
      nodes: [
        { id: "network-team", display_label: "Network team", __typename: "CoreAccountGroup" },
      ],
      deletedIds: [],
    },
  },
  sources: {
    nodes: [{ id: "netbox", display_label: "NetBox", __typename: "CoreRepository" }],
    deletedIds: [],
  },
};

const NO_OWNER: FormMetadataValue = {
  owners: { status: "no-owner" },
  sources: { nodes: [], deletedIds: [] },
};

const MANAGEMENT_POOL: PoolValue = {
  from_pool: { id: "management", name: "Management addresses pool", kind: "CoreIPAddressPool" },
};

const MANAGEMENT_POOL_SOURCE = {
  type: "pool",
  id: "management",
  kind: "CoreIPAddressPool",
  label: "Management addresses pool",
  defaultPrefixLength: null,
  defaultAllocatedKind: null,
} as const;

describe("updateFormFieldValue - typed values", () => {
  const schemaDefault: FormAttributeValue = { source: { type: "schema" }, value: "core" };

  it("marks a typed value as the user's own", () => {
    // GIVEN
    const currentValue = schemaDefault;

    // WHEN
    const result = updateFormFieldValue({
      value: "edge",
      currentValue,
      defaultValue: schemaDefault,
    });

    // THEN
    expect(result).toStrictEqual({ source: { type: "user" }, value: "edge" });
  });

  it("gives back the default when the user types the default value again", () => {
    // GIVEN
    const currentValue: FormAttributeValue = { source: { type: "user" }, value: "edge" };

    // WHEN
    const result = updateFormFieldValue({
      value: "core",
      currentValue,
      defaultValue: schemaDefault,
    });

    // THEN
    expect(result).toStrictEqual(schemaDefault);
  });

  it("gives back a copy of the default, so editing the field never changes the default", () => {
    // GIVEN
    const currentValue: FormAttributeValue = { source: { type: "user" }, value: "edge" };

    // WHEN
    const result = updateFormFieldValue({
      value: "core",
      currentValue,
      defaultValue: schemaDefault,
    });

    // THEN
    expect(result).not.toBe(schemaDefault);
  });

  it("finds the default by content for a list", () => {
    // GIVEN
    const listDefault: FormAttributeValue = { source: { type: "schema" }, value: ["a", "b"] };

    // WHEN
    const result = updateFormFieldValue({
      value: ["a", "b"],
      currentValue: listDefault,
      defaultValue: listDefault,
    });

    // THEN
    expect(result).toStrictEqual(listDefault);
  });

  it("finds the default by content for a node", () => {
    // GIVEN
    const nodeDefault: FormRelationshipValue = {
      source: { type: "user" },
      value: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
      currentValue: nodeDefault,
      defaultValue: nodeDefault,
    });

    // THEN
    expect(result).toStrictEqual(nodeDefault);
  });

  it("marks an emptied field as the user's choice when the default is not empty", () => {
    // GIVEN
    const currentValue = schemaDefault;

    // WHEN
    const result = updateFormFieldValue({ value: null, currentValue, defaultValue: schemaDefault });

    // THEN
    expect(result).toStrictEqual({ source: { type: "user" }, value: null });
  });

  it("gives back the default when the user empties a field whose default is empty", () => {
    // GIVEN
    const emptyDefault: FormAttributeValue = { source: { type: "schema" }, value: null };

    // WHEN
    const result = updateFormFieldValue({
      value: null,
      currentValue: { source: { type: "user" }, value: "edge" },
      defaultValue: emptyDefault,
    });

    // THEN
    expect(result).toStrictEqual(emptyDefault);
  });

  it("marks the value as the user's own when the field has no default", () => {
    // GIVEN
    const currentValue: FormAttributeValue = { source: { type: "schema" }, value: null };

    // WHEN
    const result = updateFormFieldValue({ value: null, currentValue });

    // THEN
    expect(result).toStrictEqual({ source: { type: "user" }, value: null });
  });

  it("gives back the default when the field is reset to its default value", () => {
    // GIVEN
    const profileDefault: FormAttributeValue = {
      source: { type: "profile", id: "edge-profile", kind: "ProfileInfraDevice", label: "Edge" },
      value: "Edge router",
    };

    // WHEN
    const result = updateFormFieldValue({
      value: profileDefault.value,
      currentValue: { source: { type: "user" }, value: null },
      defaultValue: profileDefault,
    });

    // THEN
    expect(result).toStrictEqual(profileDefault);
  });

  it("gives back the default when a field holding a pending allocation is reset", () => {
    // GIVEN
    const pendingAllocation: FormAttributeValue = {
      source: { type: "pool", id: "loopbacks", kind: "CoreIPAddressPool", label: "Loopbacks pool" },
      value: { from_pool: { id: "loopbacks", prefixLength: 24 } },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: pendingAllocation.value,
      currentValue: { source: { type: "user" }, value: null },
      defaultValue: pendingAllocation,
    });

    // THEN
    expect(result).toStrictEqual(pendingAllocation);
  });
});

describe.each<{ fieldKind: string; original: FormAttributeValue | FormRelationshipValue }>([
  {
    fieldKind: "relationship",
    original: {
      source: { type: "pool", id: "loopbacks", kind: "CoreIPAddressPool", label: "Loopbacks pool" },
      value: { id: "addr-id", display_label: "10.0.0.31/24", __typename: "IpamIPAddress" },
    },
  },
  {
    fieldKind: "attribute",
    original: {
      source: { type: "pool", id: "loopbacks", kind: "CoreIPAddressPool", label: "Loopbacks pool" },
      value: { from_pool: { id: "loopbacks", prefixLength: 24, allocatedKind: "IpamIPAddress" } },
    },
  },
])("updateFormFieldValue - pool picked on a $fieldKind", ({ original }) => {
  it("restores the existing allocation when the original pool is picked again, whatever the new prefix length", () => {
    // GIVEN
    const pool: PoolValue = {
      from_pool: {
        id: "loopbacks",
        name: "Loopbacks pool",
        kind: "CoreIPAddressPool",
        prefixLength: 28,
      },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: pool,
      currentValue: original,
      defaultValue: original,
    });

    // THEN
    expect(result).toStrictEqual(original);
  });

  it("restores the existing allocation when the original pool is picked again with the kind it holds", () => {
    // GIVEN
    const pool: PoolValue = {
      from_pool: {
        id: "loopbacks",
        name: "Loopbacks pool",
        kind: "CoreIPAddressPool",
        allocatedKind: "IpamIPAddress",
      },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: pool,
      currentValue: original,
      defaultValue: original,
    });

    // THEN
    expect(result).toStrictEqual(original);
  });

  it("asks for a new allocation when the original pool is picked again with another kind", () => {
    // GIVEN
    const pool: PoolValue = {
      from_pool: {
        id: "loopbacks",
        name: "Loopbacks pool",
        kind: "CoreIPAddressPool",
        allocatedKind: "InfraIPAddress",
      },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: pool,
      currentValue: original,
      defaultValue: original,
    });

    // THEN
    expect(result).toStrictEqual({
      source: { ...MANAGEMENT_POOL_SOURCE, id: "loopbacks", label: "Loopbacks pool" },
      value: { from_pool: { id: "loopbacks", allocatedKind: "InfraIPAddress" } },
    });
  });

  it("asks for a new allocation from another pool, with the prefix length the user typed", () => {
    // GIVEN
    const pool: PoolValue = {
      from_pool: { ...MANAGEMENT_POOL.from_pool, prefixLength: 16, defaultPrefixLength: 8 },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: pool,
      currentValue: original,
      defaultValue: original,
    });

    // THEN
    expect(result).toStrictEqual({
      source: { ...MANAGEMENT_POOL_SOURCE, defaultPrefixLength: 8 },
      value: { from_pool: { id: "management", prefixLength: 16 } },
    });
  });

  it("asks for a new allocation of the kind the user chose", () => {
    // GIVEN
    const pool: PoolValue = {
      from_pool: { ...MANAGEMENT_POOL.from_pool, allocatedKind: "IpamIPAddress" },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: pool,
      currentValue: original,
      defaultValue: original,
    });

    // THEN
    expect(result).toStrictEqual({
      source: MANAGEMENT_POOL_SOURCE,
      value: { from_pool: { id: "management", allocatedKind: "IpamIPAddress" } },
    });
  });

  it("sends no kind when the user chose none", () => {
    // GIVEN
    const pool = MANAGEMENT_POOL;

    // WHEN
    const result = updateFormFieldValue({
      value: pool,
      currentValue: original,
      defaultValue: original,
    });

    // THEN
    expect(result).toStrictEqual({
      source: MANAGEMENT_POOL_SOURCE,
      value: { from_pool: { id: "management" } },
    });
  });

  it("keeps the pool's own default kind on the source, for the kind placeholder", () => {
    // GIVEN
    const pool: PoolValue = {
      from_pool: { ...MANAGEMENT_POOL.from_pool, defaultAllocatedKind: "IpamIPAddress" },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: pool,
      currentValue: original,
      defaultValue: original,
    });

    // THEN
    expect(result).toStrictEqual({
      source: { ...MANAGEMENT_POOL_SOURCE, defaultAllocatedKind: "IpamIPAddress" },
      value: { from_pool: { id: "management" } },
    });
  });

  it("keeps neither IP default on the source of a number pool", () => {
    // GIVEN
    const pool: PoolValue = {
      from_pool: {
        id: "numbers",
        name: "Numbers pool",
        kind: "CoreNumberPool",
        defaultPrefixLength: 24,
        defaultAllocatedKind: "IpamIPAddress",
      },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: pool,
      currentValue: original,
      defaultValue: original,
    });

    // THEN
    expect(result).toStrictEqual({
      source: { type: "pool", id: "numbers", kind: "CoreNumberPool", label: "Numbers pool" },
      value: { from_pool: { id: "numbers" } },
    });
  });
});

describe("updateFormFieldValue - number pool picked on a number attribute", () => {
  const loopbackIdsPool: PoolValue = {
    from_pool: { id: "loopback-ids", name: "Loopback ids pool", kind: "CoreNumberPool" },
  };
  const loopbackIdsSource = {
    type: "pool",
    id: "loopback-ids",
    kind: "CoreNumberPool",
    label: "Loopback ids pool",
  } as const;
  const tracked: FormAttributeValue = {
    source: { type: "pool", id: "vlan-ids", kind: "CoreNumberPool", label: "VLAN ids pool" },
    value: { from_pool: { id: "vlan-ids", number: 42 } },
  };

  it("keeps the number staged in the pool tab", () => {
    // GIVEN
    const staged: FormAttributeValue = {
      source: { type: "pool", id: "vlan-ids", kind: "CoreNumberPool", label: "VLAN ids pool" },
      value: { from_pool: { id: "vlan-ids", number: 7 } },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: loopbackIdsPool,
      currentValue: staged,
      defaultValue: tracked,
    });

    // THEN
    expect(result).toStrictEqual({
      source: loopbackIdsSource,
      value: { from_pool: { id: "loopback-ids", number: 7 } },
    });
  });

  it("keeps the number the node holds when a pool records it", () => {
    // GIVEN
    const currentValue = tracked;

    // WHEN
    const result = updateFormFieldValue({
      value: loopbackIdsPool,
      currentValue,
      defaultValue: tracked,
    });

    // THEN
    expect(result).toStrictEqual({
      source: loopbackIdsSource,
      value: { from_pool: { id: "loopback-ids", number: 42 } },
    });
  });

  it("keeps the number the node holds when the user set it", () => {
    // GIVEN
    const userValue: FormAttributeValue = { source: { type: "user" }, value: 12 };

    // WHEN
    const result = updateFormFieldValue({
      value: loopbackIdsPool,
      currentValue: userValue,
      defaultValue: userValue,
    });

    // THEN
    expect(result).toStrictEqual({
      source: loopbackIdsSource,
      value: { from_pool: { id: "loopback-ids", number: 12 } },
    });
  });

  it("lets the pool pick the number when the field holds a schema default", () => {
    // GIVEN
    const schemaDefault: FormAttributeValue = { source: { type: "schema" }, value: 100 };

    // WHEN
    const result = updateFormFieldValue({
      value: loopbackIdsPool,
      currentValue: schemaDefault,
      defaultValue: schemaDefault,
    });

    // THEN
    expect(result).toStrictEqual({
      source: loopbackIdsSource,
      value: { from_pool: { id: "loopback-ids" } },
    });
  });

  it("restores a copy of the node's value when its own pool is picked again", () => {
    // GIVEN
    const staged: FormAttributeValue = {
      source: loopbackIdsSource,
      value: { from_pool: { id: "loopback-ids", number: 7 } },
    };
    const vlanIdsPool: PoolValue = {
      from_pool: { id: "vlan-ids", name: "VLAN ids pool", kind: "CoreNumberPool" },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: vlanIdsPool,
      currentValue: staged,
      defaultValue: tracked,
    });

    // THEN
    expect(result).toStrictEqual(tracked);
    expect(result).not.toBe(tracked);
  });

  it("reserves no number from a pool that is not a number pool", () => {
    // GIVEN
    const userValue: FormAttributeValue = { source: { type: "user" }, value: 12 };

    // WHEN
    const result = updateFormFieldValue({
      value: MANAGEMENT_POOL,
      currentValue: tracked,
      defaultValue: userValue,
    });

    // THEN
    expect(result).toStrictEqual({
      source: MANAGEMENT_POOL_SOURCE,
      value: { from_pool: { id: "management" } },
    });
  });
});

describe("updateFormFieldValue - owners and sources of the field", () => {
  const schemaDefault: FormAttributeValue = {
    source: { type: "schema" },
    value: "core",
    metadata: NO_OWNER,
  };
  const ownedValue: FormAttributeValue = {
    source: { type: "user" },
    value: "edge",
    metadata: NETWORK_TEAM_OWNS,
  };

  it("keeps them when the user types a new value", () => {
    // GIVEN
    const currentValue = ownedValue;

    // WHEN
    const result = updateFormFieldValue({
      value: "core-2",
      currentValue,
      defaultValue: schemaDefault,
    });

    // THEN
    expect(result).toStrictEqual({
      source: { type: "user" },
      value: "core-2",
      metadata: NETWORK_TEAM_OWNS,
    });
  });

  it("keeps the current ones, not the default's, when the user types the default value again", () => {
    // GIVEN
    const currentValue = ownedValue;

    // WHEN
    const result = updateFormFieldValue({
      value: "core",
      currentValue,
      defaultValue: schemaDefault,
    });

    // THEN
    expect(result).toStrictEqual({ ...schemaDefault, metadata: NETWORK_TEAM_OWNS });
  });

  it("keeps the current ones when the field is reset to its default", () => {
    // GIVEN
    const currentValue: FormAttributeValue = {
      source: { type: "user" },
      value: null,
      metadata: NETWORK_TEAM_OWNS,
    };

    // WHEN
    const result = updateFormFieldValue({
      value: schemaDefault.value,
      currentValue,
      defaultValue: schemaDefault,
    });

    // THEN
    expect(result).toStrictEqual({ ...schemaDefault, metadata: NETWORK_TEAM_OWNS });
  });

  it("keeps them when the user sets a field without a default empty", () => {
    // GIVEN
    const currentValue = ownedValue;

    // WHEN
    const result = updateFormFieldValue({ value: null, currentValue });

    // THEN
    expect(result).toStrictEqual({
      source: { type: "user" },
      value: null,
      metadata: NETWORK_TEAM_OWNS,
    });
  });

  it("keeps them when the user picks a pool", () => {
    // GIVEN
    const currentValue = ownedValue;

    // WHEN
    const result = updateFormFieldValue({
      value: MANAGEMENT_POOL,
      currentValue,
      defaultValue: schemaDefault,
    });

    // THEN
    expect(result).toStrictEqual({
      source: MANAGEMENT_POOL_SOURCE,
      value: { from_pool: { id: "management" } },
      metadata: NETWORK_TEAM_OWNS,
    });
  });

  it("keeps them when the original pool is picked again", () => {
    // GIVEN
    const allocated: FormRelationshipValue = {
      source: { type: "pool", id: "management", kind: "CoreIPAddressPool", label: "Management" },
      value: { id: "addr-id", display_label: "10.0.0.31/24", __typename: "IpamIPAddress" },
      metadata: NO_OWNER,
    };
    const currentValue: FormRelationshipValue = {
      source: { type: "user" },
      value: null,
      metadata: NETWORK_TEAM_OWNS,
    };

    // WHEN
    const result = updateFormFieldValue({
      value: MANAGEMENT_POOL,
      currentValue,
      defaultValue: allocated,
    });

    // THEN
    expect(result).toStrictEqual({ ...allocated, metadata: NETWORK_TEAM_OWNS });
  });

  it("keeps them when a number pool reserves the staged number", () => {
    // GIVEN
    const currentValue: FormAttributeValue = {
      source: { type: "user" },
      value: 12,
      metadata: NETWORK_TEAM_OWNS,
    };
    const numberPool: PoolValue = {
      from_pool: { id: "loopback-ids", name: "Loopback ids pool", kind: "CoreNumberPool" },
    };

    // WHEN
    const result = updateFormFieldValue({
      value: numberPool,
      currentValue,
      defaultValue: currentValue,
    });

    // THEN
    expect(result).toStrictEqual({
      source: {
        type: "pool",
        id: "loopback-ids",
        kind: "CoreNumberPool",
        label: "Loopback ids pool",
      },
      value: { from_pool: { id: "loopback-ids", number: 12 } },
      metadata: NETWORK_TEAM_OWNS,
    });
  });

  it("adds none when the field holds none", () => {
    // GIVEN
    const currentValue: FormAttributeValue = { source: { type: "user" }, value: "edge" };

    // WHEN
    const result = updateFormFieldValue({ value: "core-2", currentValue });

    // THEN
    expect(result).not.toHaveProperty("metadata");
  });

  it("keeps the default's when the field has no current value yet", () => {
    // GIVEN
    const currentValue = undefined;

    // WHEN
    const result = updateFormFieldValue({
      value: "core",
      currentValue,
      defaultValue: schemaDefault,
    });

    // THEN
    expect(result).toStrictEqual(schemaDefault);
  });
});
