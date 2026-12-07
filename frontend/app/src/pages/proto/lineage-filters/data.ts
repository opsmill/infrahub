export type LineageKind =
  | "account"
  | "group"
  | "repository"
  | "number-pool"
  | "ip-pool"
  | "profile"
  | "template";

export type LineageNode = { id: string; label: string; kind: LineageKind };

const REPO_EDGE: LineageNode = {
  id: "repo-edge",
  label: "infrahub-demo-edge-configuration-and-topology",
  kind: "repository",
};
const REPO_NETBOX: LineageNode = { id: "repo-netbox", label: "netbox-sync", kind: "repository" };
const ACC_ADMIN: LineageNode = { id: "acc-admin", label: "admin", kind: "account" };
const ACC_ANA: LineageNode = {
  id: "acc-ana",
  label: "Ana Lucía Fernández-Villanueva",
  kind: "account",
};
const ACC_CI: LineageNode = { id: "acc-ci", label: "ci-bot", kind: "account" };
const GRP_NETOPS: LineageNode = {
  id: "grp-netops",
  label: "Network Operations — EMEA Infrastructure Engineering",
  kind: "group",
};
const GRP_SEC: LineageNode = { id: "grp-sec", label: "Security", kind: "group" };
const POOL_ASN: LineageNode = { id: "pool-asn", label: "Device ASN pool", kind: "number-pool" };
const POOL_LO: LineageNode = { id: "pool-lo", label: "Loopback IPv4 pool", kind: "ip-pool" };
const PROFILE_EDGE: LineageNode = {
  id: "profile-edge",
  label: "Edge router defaults",
  kind: "profile",
};

const TEMPLATE_EDGE: LineageNode = {
  id: "template-edge",
  label: "Edge router template",
  kind: "template",
};

/** Owners can be accounts, account groups or repositories (LineageOwner). */
export const OWNERS: LineageNode[] = [
  ACC_ADMIN,
  ACC_ANA,
  ACC_CI,
  GRP_NETOPS,
  GRP_SEC,
  REPO_EDGE,
  REPO_NETBOX,
];

/** Sources can also be resource pools and profiles (LineageSource). */
export const SOURCES: LineageNode[] = [
  ACC_ADMIN,
  ACC_ANA,
  ACC_CI,
  GRP_NETOPS,
  REPO_EDGE,
  REPO_NETBOX,
  POOL_ASN,
  POOL_LO,
  PROFILE_EDGE,
  TEMPLATE_EDGE,
];

export const NODE_BY_ID = Object.fromEntries(
  [...OWNERS, ...SOURCES].map((node) => [node.id, node])
) as Record<string, LineageNode>;

// Fields of the demo InfraDevice schema, in its order_weight order.
export const ATTRIBUTE_FIELDS = [
  { name: "name", label: "Name" },
  { name: "description", label: "Description" },
  { name: "computed_description", label: "Computed Description" },
  { name: "type", label: "Type" },
  { name: "status", label: "Status" },
  { name: "role", label: "Role" },
] as const;

export const RELATIONSHIP_FIELDS = [
  { name: "site", label: "Site" },
  { name: "asn", label: "Asn" },
  { name: "tags", label: "Tags" },
  { name: "primary_address", label: "Primary IP Address" },
  { name: "platform", label: "Platform" },
  { name: "mlag_domain", label: "Mlag Domain" },
] as const;

type AttributeField = (typeof ATTRIBUTE_FIELDS)[number]["name"];
type RelationshipField = (typeof RELATIONSHIP_FIELDS)[number]["name"];
export type LineageField = AttributeField | RelationshipField;

export const FIELD_ORDER: LineageField[] = [
  "site",
  "name",
  "description",
  "computed_description",
  "type",
  "status",
  "role",
  "asn",
  "tags",
  "primary_address",
  "platform",
  "mlag_domain",
];

/** Icons the real filter menu and column headers give each field. */
export const FIELD_ICONS: Record<LineageField, string> = {
  site: "ri:building-line",
  name: "mdi:text",
  description: "mdi:text",
  computed_description: "mdi:text",
  type: "mdi:text",
  status: "mdi:format-list-bulleted-square",
  role: "mdi:format-list-bulleted-square",
  asn: "mdi:bank-circle-outline",
  tags: "mdi:tag-multiple",
  primary_address: "mdi:ip-outline",
  platform: "mdi:application-cog-outline",
  mlag_domain: "mdi:cube-outline",
};

/** Dropdown choices of the demo schema, with their labels and colours. */
export const CHOICES: Record<
  "status" | "role",
  Record<string, { label: string; color: string }>
> = {
  status: {
    provisioning: { label: "Provisioning", color: "#ffff7f" },
    maintenance: { label: "Maintenance", color: "#ffd27f" },
    drained: { label: "Drained", color: "#bfbfbf" },
    active: { label: "Active", color: "#7fbf7f" },
  },
  role: {
    spine: { label: "Spine Router", color: "#aeeeee" },
    leaf: { label: "Leaf Switch", color: "#e6e6fa" },
    edge: { label: "Edge Router", color: "#bf7fbf" },
    core: { label: "Core Router", color: "#7f7fff" },
  },
};

type Lineage = { owner: string | null; source: string | null };

export type Device = {
  id: string;
  name: string;
  description: string;
  computed_description: string;
  type: string;
  /** Dropdown choice name. */
  status: string;
  /** Dropdown choice name. */
  role: string;
  site: string;
  asn: string;
  tags: string[];
  primary_address: string;
  platform: string;
  mlag_domain: string;
  /** Owner and source of the node itself. */
  node: Lineage;
  /** Owner and source of each attribute value and each relationship. */
  fields: Record<LineageField, Lineage>;
};

// Peer display labels as the demo dataset names them, so the real peer pickers match the rows.
const SITES = ["atl1", "den1", "dfw1", "jfk1", "ord1"];
const ROLES = ["edge", "core", "leaf", "spine"];
const PLATFORMS = ["Arista EOS", "Cisco IOS", "Cisco IOS XR", "Juniper JunOS"];
const TYPES: Record<string, string> = {
  "Arista EOS": "7280R3",
  "Cisco IOS": "C9300-48P",
  "Cisco IOS XR": "ASR-9901",
  "Juniper JunOS": "MX204",
};
const ASNS = [
  "AS174 174",
  "AS701 701",
  "AS1239 1239",
  "AS1299 1299",
  "AS2914 2914",
  "AS3257 3257",
  "AS3356 3356",
  "AS3491 3491",
  "AS5511 5511",
  "AS6453 6453",
  "AS6461 6461",
  "AS6762 6762",
  "AS6939 6939",
  "AS7018 7018",
  "AS7922 7922",
  "AS8220 8220",
  "AS20710 20710",
  "AS24115 24115",
  "AS64496 64496",
];
const TAGS = ["blue", "green", "red"];
const STATUSES = ["active", "active", "active", "provisioning", "maintenance"];

function sameOnEveryField(owner: string | null, source: string | null) {
  const fields = {} as Record<LineageField, Lineage>;
  for (const name of FIELD_ORDER) {
    fields[name] = { owner, source };
  }
  // The ASN always comes from the pool, whoever created the device.
  fields.asn = { owner: null, source: POOL_ASN.id };
  return fields;
}

function pick<T>(list: readonly T[], i: number): T {
  return list[i % list.length] as T;
}

function buildDevice(i: number): Device {
  const site = pick(SITES, i);
  const role = pick(ROLES, i);
  const platform = pick(PLATFORMS, i);
  const type = TYPES[platform] ?? "";
  const roleLabel = CHOICES.role[role]?.label ?? role;
  const base = {
    id: `device-${i}`,
    name: `${site}-${role}${(i % 3) + 1}`,
    description: `${roleLabel} for ${site.toUpperCase()}`,
    computed_description: `${type} device used as ${role} on ${site}`,
    type,
    status: pick(STATUSES, i),
    role,
    site,
    asn: pick(ASNS, i),
    tags: i % 4 === 0 ? [pick(TAGS, i), pick(TAGS, i + 1)] : [pick(TAGS, i)],
    primary_address: `10.0.0.${i + 1}/32`,
    platform,
    mlag_domain: role === "leaf" ? `${site}-leaf-12` : "",
  };

  // Loaded from the demo Git repository, which owns and sources the node and every value.
  if (i < 22) {
    return {
      ...base,
      node: { owner: REPO_EDGE.id, source: REPO_EDGE.id },
      fields: sameOnEveryField(REPO_EDGE.id, REPO_EDGE.id),
    };
  }

  // Imported from NetBox. NetOps owns the node but only took ownership of the name and role values.
  if (i < 30) {
    const fields = sameOnEveryField(null, REPO_NETBOX.id);
    fields.name.owner = GRP_NETOPS.id;
    fields.role.owner = GRP_NETOPS.id;
    return { ...base, node: { owner: GRP_NETOPS.id, source: REPO_NETBOX.id }, fields };
  }

  // Created by hand in the web interface; admin later edited descriptions.
  if (i < 36) {
    const fields = sameOnEveryField(ACC_ANA.id, ACC_ANA.id);
    fields.description = { owner: ACC_ANA.id, source: ACC_ADMIN.id };
    // Security owns this one status value, not the device.
    if (i === 33) fields.status = { owner: GRP_SEC.id, source: ACC_CI.id };
    return { ...base, node: { owner: ACC_ANA.id, source: ACC_ANA.id }, fields };
  }

  // Created by automation, without an owner; the status comes from a profile.
  if (i < 38) {
    const fields = sameOnEveryField(null, ACC_CI.id);
    fields.status = { owner: null, source: PROFILE_EDGE.id };
    return { ...base, node: { owner: null, source: ACC_CI.id }, fields };
  }

  return { ...base, node: { owner: null, source: null }, fields: sameOnEveryField(null, null) };
}

export const DEVICES: Device[] = Array.from({ length: 40 }, (_, i) => buildDevice(i));
Object.assign(DEVICES[4] as Device, {
  name: "dfw1-edge-border-leaf-pair-a-temporary-migration-01",
  site: "dfw1",
  description:
    "Temporary border leaf used during the Dallas data center migration — remove after cutover in Q3",
});
(DEVICES[9] as Device).description = "";
(DEVICES[17] as Device).description = "";

////////////////////////////////////////////////////////////////////////////////////////////////////
// Filters

export type LineageKey = "owner" | "source";

export type LineageScope = { type: "node" } | { type: "field"; field: LineageField };

export type LineageFilter = { key: LineageKey; scope: LineageScope; value: string };

/** A peer picked in the real relationship picker. */
export type PeerValue = { id: string; display_label: string };

/** A value filter, as the production filter forms build them. */
export type FieldFilter =
  | { condition: "contains"; value: string }
  | { condition: "is any of"; value: PeerValue[] }
  | { condition: "is empty" | "is not empty" };

export type ProtoFilters = {
  search: string;
  fields: Partial<Record<LineageField, FieldFilter>>;
  lineage: LineageFilter[];
};

export const EMPTY_FILTERS: ProtoFilters = { search: "", fields: {}, lineage: [] };

export const NODE_SCOPE: LineageScope = { type: "node" };

function scopeId(scope: LineageScope) {
  return scope.type === "field" ? scope.field : scope.type;
}

export function lineageFilterId(filter: Pick<LineageFilter, "key" | "scope">) {
  return `${filter.key}:${scopeId(filter.scope)}`;
}

export function isRelationshipField(field: LineageField) {
  return RELATIONSHIP_FIELDS.some((f) => f.name === field);
}

export function fieldLabel(field: LineageField) {
  return (
    [...ATTRIBUTE_FIELDS, ...RELATIONSHIP_FIELDS].find((f) => f.name === field)?.label ?? field
  );
}

/** The value as a tag shows it: a dropdown shows its choice label. */
export function displayValue(field: LineageField, value: string) {
  if (field === "status" || field === "role") return CHOICES[field][value]?.label ?? value;
  return value;
}

function fieldValues(device: Device, field: LineageField): string[] {
  const value = device[field];
  return (Array.isArray(value) ? value : [value]).filter(Boolean);
}

function lineageValues(device: Device, key: LineageKey, scope: LineageScope) {
  switch (scope.type) {
    case "node":
      return [device.node[key]];
    case "field":
      return [device.fields[scope.field][key]];
  }
}

function matchesField(device: Device, field: LineageField, filter: FieldFilter) {
  const values = fieldValues(device, field);
  switch (filter.condition) {
    case "is empty":
      return values.length === 0;
    case "is not empty":
      return values.length > 0;
    case "contains":
      return values.some((v) => v.toLowerCase().includes(filter.value.toLowerCase()));
    case "is any of":
      return filter.value.some((peer) => values.includes(peer.display_label));
  }
}

export function applyFilters(devices: Device[], filters: ProtoFilters) {
  const search = filters.search.trim().toLowerCase();
  const fieldFilters = Object.entries(filters.fields) as Array<[LineageField, FieldFilter]>;
  return devices.filter(
    (device) =>
      (!search || device.name.toLowerCase().includes(search)) &&
      fieldFilters.every(([field, filter]) => matchesField(device, field, filter)) &&
      filters.lineage.every((f) => lineageValues(device, f.key, f.scope).includes(f.value))
  );
}

export function setFieldFilter(
  filters: ProtoFilters,
  field: LineageField,
  filter: FieldFilter | null
): ProtoFilters {
  const { [field]: _, ...rest } = filters.fields;
  return { ...filters, fields: filter ? { ...rest, [field]: filter } : rest };
}

/** Adds the filter, replacing one on the same key and level, and the one being edited. */
export function upsertLineage(
  filters: ProtoFilters,
  next: LineageFilter,
  replacing?: string
): ProtoFilters {
  const nextId = lineageFilterId(next);
  const kept = filters.lineage.filter((f) => {
    const id = lineageFilterId(f);
    return id !== nextId && id !== replacing;
  });
  return { ...filters, lineage: [...kept, next] };
}

export function removeLineage(filters: ProtoFilters, id: string): ProtoFilters {
  return { ...filters, lineage: filters.lineage.filter((f) => lineageFilterId(f) !== id) };
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Labels and the GraphQL filter each choice maps to

export function keyLabel(key: LineageKey) {
  return key === "owner" ? "Owner" : "Source";
}

export type ApiFilter = { name: string; existsToday: boolean; note?: string };

export function toApiFilter(filter: Pick<LineageFilter, "key" | "scope">): ApiFilter {
  const { key, scope } = filter;
  switch (scope.type) {
    case "node":
      return {
        name: `node_metadata__${key}__id`,
        existsToday: false,
        note: "Nodes have no owner or source field in the API",
      };
    case "field":
      if (isRelationshipField(scope.field)) {
        return {
          name: `${scope.field}__${key}__id`,
          existsToday: false,
          note: `${scope.field}__name__${key}__id exists but filters the peer's name`,
        };
      }
      return { name: `${scope.field}__${key}__id`, existsToday: true };
  }
}
