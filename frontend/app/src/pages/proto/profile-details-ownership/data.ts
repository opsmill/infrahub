/** Mocked: no device profile exists on the local instance and the API does not return given owners or sources yet. */

export type LineageNode = { id: string; label: string; kind: string; url?: string };
export type LineageState = "inherit" | "none" | "own";
export type LineageValue = { state: LineageState; nodes: LineageNode[] };

/** What a node using the profile gets for one field, or for the node itself. */
export type Given = { owners: LineageValue; sources: LineageValue };

export type OwnerOrigin = { type: "self" } | { type: "node" };

/** The profile's own metadata: stays on the profile, never passed to nodes. */
export type OwnMetadata = {
  owners: LineageNode[];
  ownersOrigin: OwnerOrigin;
  source: LineageNode | null;
  updatedAt: string;
  updatedBy: string;
};

export const ACCOUNT_GROUP = "CoreAccountGroup";
export const ACCOUNT = "CoreAccount";
export const REPOSITORY = "CoreRepository";

const NETOPS: LineageNode = {
  id: "grp-netops",
  label: "Network Operations — EMEA Infrastructure Engineering",
  kind: ACCOUNT_GROUP,
};
const SECURITY: LineageNode = { id: "grp-sec", label: "Security", kind: ACCOUNT_GROUP };
const ANA: LineageNode = { id: "acc-ana", label: "Ana Lucía Fernández-Villanueva", kind: ACCOUNT };
const CI_BOT: LineageNode = { id: "acc-ci", label: "ci-bot", kind: ACCOUNT };
const PLATFORM: LineageNode = {
  id: "grp-platform",
  label: "Platform engineering",
  kind: ACCOUNT_GROUP,
};
const AUTOMATION: LineageNode = {
  id: "grp-automation",
  label: "Network automation",
  kind: ACCOUNT_GROUP,
};
const REPO_EDGE: LineageNode = {
  id: "repo-edge",
  label: "infrahub-demo-edge-configuration-and-topology",
  kind: REPOSITORY,
};
const REPO_CORE: LineageNode = {
  id: "repo-core",
  label: "network-golden-configurations-core-and-aggregation-layers",
  kind: REPOSITORY,
};
const ADMIN: LineageNode = { id: "acc-admin", label: "admin", kind: ACCOUNT };

const INHERIT: LineageValue = { state: "inherit", nodes: [] };
const NONE: LineageValue = { state: "none", nodes: [] };
const own = (...nodes: LineageNode[]): LineageValue => ({ state: "own", nodes });

export const PROFILE_KIND = "ProfileInfraDevice";
export const PROFILE_ID = "proto-profile-edge-atl";
export const PROFILE_NAME = "Edge router defaults — Atlanta core routers (MX204)";

/** Profile settings: they configure the profile and give nothing to nodes. */
export const PROFILE_SETTINGS = ["profile_name", "profile_priority"];

const HOURS = 60 * 60 * 1000;
const ago = (hours: number) => new Date(Date.now() - hours * HOURS).toISOString();

/** The profile node's own metadata, shown in the header popover. */
export const PROFILE_OWN = {
  owners: [AUTOMATION],
  source: ADMIN,
  createdAt: ago(24 * 9),
  createdBy: "admin",
  updatedAt: ago(3),
  updatedBy: "Ana Lucía Fernández-Villanueva",
};

/** What the device node itself gets from the profile. */
export const DEVICE_GIVEN: Given = { owners: own(NETOPS, SECURITY), sources: own(REPO_EDGE) };

/** Cases for the device object's owner and source, worst content included. */
export const DEVICE_CASES: Array<{ key: string; name: string; given: Given }> = [
  { key: "typical", name: "2 owners, 1 source", given: DEVICE_GIVEN },
  {
    key: "many",
    name: "6 owners, 2 sources",
    given: {
      owners: own(NETOPS, SECURITY, ANA, CI_BOT, PLATFORM, AUTOMATION),
      sources: own(REPO_EDGE, REPO_CORE),
    },
  },
  { key: "partial", name: "Source not set", given: { owners: own(NETOPS), sources: INHERIT } },
  { key: "cleared", name: "No owner, no source", given: { owners: NONE, sources: NONE } },
  { key: "unset", name: "Nothing set", given: { owners: INHERIT, sources: INHERIT } },
];

const fieldOwn = (hours: number): OwnMetadata => ({
  owners: [AUTOMATION],
  ownersOrigin: { type: "node" },
  source: ADMIN,
  updatedAt: ago(hours),
  updatedBy: "admin",
});

export type FieldMock = {
  value: unknown;
  given: Given | null;
  own: OwnMetadata;
};

const SITE = {
  id: "18eef3fd-8941-fe37-3945-c51e6ee94752",
  display_label: "atl1",
  __typename: "LocationSite",
};
const PLATFORM_JUNOS = {
  id: "18eef3f5-d5d2-7493-394d-c5149efc25b0",
  display_label: "Juniper JunOS",
  __typename: "InfraPlatform",
};
const ASN = {
  id: "18eef3f6-1c58-6af5-394b-c51e40ce18bf",
  display_label: "AS64496 64496",
  __typename: "InfraAutonomousSystem",
};
const TAGS = [
  { id: "18eef3f6-872f-4c8e-394b-c519939174fd", display_label: "blue", __typename: "BuiltinTag" },
  { id: "18eef3f6-a9ad-48b9-394f-c51a25b456ea", display_label: "green", __typename: "BuiltinTag" },
  { id: "18eef3f6-a9a7-d72b-3946-c514f092e285", display_label: "red", __typename: "BuiltinTag" },
];

/** Values and metadata per field name; fields left out have no value on the profile. */
export const FIELDS: Record<string, FieldMock> = {
  profile_name: { value: PROFILE_NAME, given: null, own: fieldOwn(3) },
  profile_priority: { value: 100, given: null, own: fieldOwn(24 * 9) },
  description: {
    value: "Defaults for MX204 core routers in Atlanta, set by the automation pipeline.",
    given: { owners: INHERIT, sources: INHERIT },
    own: fieldOwn(26),
  },
  type: {
    value: "MX204",
    given: { owners: own(ANA, NETOPS, CI_BOT, SECURITY, PLATFORM), sources: INHERIT },
    own: fieldOwn(26),
  },
  status: {
    value: { value: "active", label: "Active", color: "#7fbf7f" },
    given: { owners: own(NETOPS), sources: INHERIT },
    own: fieldOwn(50),
  },
  role: {
    value: { value: "core", label: "Core Router", color: "#7f7fff" },
    given: { owners: NONE, sources: own(REPO_EDGE) },
    own: fieldOwn(50),
  },
  site: { value: SITE, given: { owners: INHERIT, sources: INHERIT }, own: fieldOwn(70) },
  asn: { value: ASN, given: { owners: INHERIT, sources: NONE }, own: fieldOwn(70) },
  primary_address: { value: null, given: { owners: INHERIT, sources: INHERIT }, own: fieldOwn(70) },
  platform: {
    value: PLATFORM_JUNOS,
    given: { owners: own(PLATFORM), sources: own(REPO_EDGE) },
    own: fieldOwn(90),
  },
  mlag_domain: { value: null, given: { owners: INHERIT, sources: INHERIT }, own: fieldOwn(90) },
  tags: { value: TAGS, given: { owners: own(SECURITY), sources: INHERIT }, own: fieldOwn(90) },
};

export const givesSomething = (given: Given | null): given is Given =>
  !!given && (given.owners.state !== "inherit" || given.sources.state !== "inherit");
