export type LineageKind =
  | "account"
  | "group"
  | "repository"
  | "number-pool"
  | "ip-pool"
  | "profile";

export type LineageNode = { id: string; label: string; kind: LineageKind };

export const KIND_SINGULAR: Record<LineageKind, string> = {
  account: "Account",
  group: "Account group",
  repository: "Repository",
  "number-pool": "Number pool",
  "ip-pool": "IP pool",
  profile: "Profile",
  template: "Template",
};

export const KIND_LABEL: Record<LineageKind, string> = {
  account: "Accounts",
  group: "Account groups",
  repository: "Repositories",
  "number-pool": "Number pools",
  "ip-pool": "IP pools",
  profile: "Profiles",
  template: "Object templates",
};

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

export const ATTRIBUTE_FIELDS = [
  { name: "name", label: "Name" },
  { name: "description", label: "Description" },
  { name: "status", label: "Status" },
  { name: "role", label: "Role" },
  { name: "asn", label: "ASN" },
] as const;

export const RELATIONSHIP_FIELDS = [
  { name: "site", label: "Site" },
  { name: "platform", label: "Platform" },
] as const;

type AttributeField = (typeof ATTRIBUTE_FIELDS)[number]["name"];
type RelationshipField = (typeof RELATIONSHIP_FIELDS)[number]["name"];
export type LineageField = AttributeField | RelationshipField;

type Lineage = { owner: string | null; source: string | null };

export type Device = {
  id: string;
  name: string;
  description: string;
  status: "Active" | "Provisioning" | "Maintenance" | "Decommissioning";
  role: string;
  site: string;
  platform: string;
  asn: string;
  /** Owner and source of the node itself. */
  node: Lineage;
  /** Owner and source of each attribute value and each relationship. */
  fields: Record<LineageField, Lineage>;
};

const SITES = ["atl1", "jfk1", "ord1", "den1", "lax1", "fra1", "ams1", "sin1"];
const ROLES = ["edge", "core", "leaf", "spine", "border-leaf"];
const PLATFORMS = ["Arista EOS", "Cisco IOS XR", "Juniper Junos", "Cisco NX-OS"];
const STATUSES: Device["status"][] = ["Active", "Active", "Active", "Provisioning", "Maintenance"];

function sameOnEveryField(owner: string | null, source: string | null) {
  const fields = {} as Record<LineageField, Lineage>;
  for (const { name } of [...ATTRIBUTE_FIELDS, ...RELATIONSHIP_FIELDS]) {
    fields[name] = { owner, source };
  }
  // The ASN always comes from the number pool, whoever created the device.
  fields.asn = { owner: null, source: POOL_ASN.id };
  return fields;
}

function buildDevice(i: number): Device {
  const site = SITES[i % SITES.length];
  const role = ROLES[i % ROLES.length];
  const base = {
    id: `device-${i}`,
    name: `${site}-${role}${(i % 3) + 1}`,
    description: `${role[0].toUpperCase()}${role.slice(1)} router for ${site.toUpperCase()}`,
    status: STATUSES[i % STATUSES.length],
    role,
    site: site.toUpperCase(),
    platform: PLATFORMS[i % PLATFORMS.length],
    asn: String(65_000 + i),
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
DEVICES[4].name = "fra1-edge-border-leaf-pair-a-temporary-migration-01";
DEVICES[4].site = "FRA1";
DEVICES[4].description =
  "Temporary border leaf used during the Frankfurt data center migration — remove after cutover in Q3";
DEVICES[9].description = "";
DEVICES[17].description = "";

////////////////////////////////////////////////////////////////////////////////////////////////////
// Filters

export type LineageKey = "owner" | "source";

/** The node level is named after the object kind of the page, as a person reads it. */
export const OBJECT_LABEL = "Device";

export type LineageScope =
  | { type: "node" }
  | { type: "any-attribute" }
  | { type: "any-relationship" }
  | { type: "field"; field: LineageField };

export type LineageFilter = { key: LineageKey; scope: LineageScope; value: string };

export type TextFilters = Partial<Record<string, string>>;

export type ProtoFilters = {
  search: string;
  text: TextFilters;
  lineage: LineageFilter[];
};

export const EMPTY_FILTERS: ProtoFilters = { search: "", text: {}, lineage: [] };

export const NODE_SCOPE: LineageScope = { type: "node" };

export function scopeId(scope: LineageScope) {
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

function lineageValues(device: Device, key: LineageKey, scope: LineageScope) {
  switch (scope.type) {
    case "node":
      return [device.node[key]];
    case "any-attribute":
      return ATTRIBUTE_FIELDS.map((f) => device.fields[f.name][key]);
    case "any-relationship":
      return RELATIONSHIP_FIELDS.map((f) => device.fields[f.name][key]);
    case "field":
      return [device.fields[scope.field][key]];
  }
}

export const IS_EMPTY = "__empty__";
export const IS_NOT_EMPTY = "__not_empty__";

function matchesText(device: Device, text: TextFilters) {
  return Object.entries(text).every(([field, value]) => {
    if (!value) return true;
    const cell = String(device[field as keyof Device] ?? "");
    if (value === IS_EMPTY) return cell === "";
    if (value === IS_NOT_EMPTY) return cell !== "";
    return cell.toLowerCase().includes(value.toLowerCase());
  });
}

export function applyFilters(devices: Device[], filters: ProtoFilters) {
  const search = filters.search.trim().toLowerCase();
  return devices.filter(
    (device) =>
      (!search || device.name.toLowerCase().includes(search)) &&
      matchesText(device, filters.text) &&
      filters.lineage.every((f) => lineageValues(device, f.key, f.scope).includes(f.value))
  );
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

export function scopeLabel(scope: LineageScope) {
  switch (scope.type) {
    case "node":
      return OBJECT_LABEL;
    case "any-attribute":
      return "Any attribute";
    case "any-relationship":
      return "Any relationship";
    case "field":
      return fieldLabel(scope.field);
  }
}

/** Tag label, for example "Node owner" or "Owner of Name". */
export function lineageFilterLabel(filter: Pick<LineageFilter, "key" | "scope">) {
  const key = keyLabel(filter.key);
  switch (filter.scope.type) {
    case "node":
      return `${OBJECT_LABEL} ${key.toLowerCase()}`;
    case "any-attribute":
      return `${key} of any attribute`;
    case "any-relationship":
      return `${key} of any relationship`;
    case "field":
      return `${key} of ${fieldLabel(filter.scope.field)}`;
  }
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
    case "any-attribute":
      return { name: `any__${key}__id`, existsToday: true };
    case "any-relationship":
      return { name: `relationship__${key}__id`, existsToday: false };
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
