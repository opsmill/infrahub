export type OwnerKind = "account" | "group";
export type Owner = { id: string; label: string; kind: OwnerKind };

export type SourceKind =
  | "account"
  | "repository"
  | "profile"
  | "template"
  | "number-pool"
  | "ip-pool"
  | "other";
export type Source = { id: string; label: string; kind: SourceKind; url?: string };

export type OriginStep =
  | { type: "field" }
  | { type: "node" }
  | { type: "profile"; label: string }
  | { type: "template"; label: string }
  | { type: "parent"; label: string };

/**
 * state "inherit" with no owners means nothing up the chain sets owners: the usual case today.
 * state "none" means someone set "no owner" on purpose.
 */
export type Ownership = {
  state: "own" | "inherit" | "none";
  owners: Owner[];
  origin: OriginStep | null;
};

export type FieldInfo = {
  label: string;
  /** True for a relationship with several peers: the API returns only its owners, the rest is on each peer link. */
  hasManyPeers: boolean;
  ownership: Ownership;
  source: Source | null;
  updatedAt: string | null;
  updatedBy?: string | null;
};

/** Mocked: the page query does not request `relationship_metadata`, which holds who changed a peer link. */
export const LINK_UPDATED_BY = "admin";

/** Profiles and templates set values on attributes and relationships, never on the node itself. */
export type NodeInfo = {
  ownership: Ownership;
  source: Source | null;
  createdAt: string | null;
  createdBy: string | null;
  updatedAt: string | null;
  updatedBy: string | null;
};

const NETOPS: Owner = {
  id: "grp-netops",
  label: "Network Operations — EMEA Infrastructure Engineering",
  kind: "group",
};
const SECURITY: Owner = { id: "grp-sec", label: "Security", kind: "group" };
const ANA: Owner = { id: "acc-ana", label: "Ana Lucía Fernández-Villanueva", kind: "account" };
const CI_BOT: Owner = { id: "acc-ci", label: "ci-bot", kind: "account" };
const ROUTING: Owner = { id: "grp-routing", label: "Routing", kind: "group" };
const PLATFORM: Owner = { id: "grp-platform", label: "Platform engineering", kind: "group" };

const REPO_EDGE: Source = {
  id: "repo-edge",
  label: "infrahub-demo-edge-configuration-and-topology",
  kind: "repository",
};
const ADMIN: Source = { id: "acc-admin", label: "admin", kind: "account" };
const POOL_ASN: Source = { id: "pool-asn", label: "Device ASN pool", kind: "number-pool" };
const PROFILE_EDGE: Source = { id: "profile-edge", label: "Edge router defaults", kind: "profile" };
const TEMPLATE_EDGE: Source = {
  id: "template-edge",
  label: "Edge router template",
  kind: "template",
};

const NOTHING_FOUND: Ownership = { state: "inherit", owners: [], origin: null };
const NO_OWNER_SET: Ownership = { state: "none", owners: [], origin: null };

type FieldCase = { ownership: Ownership; source: Source | null };

export type Scenario = {
  name: string;
  field: (index: number) => FieldCase;
  node: { ownership: Ownership; source: Source | null };
};

const MIXED_CASES: FieldCase[] = [
  {
    source: REPO_EDGE,
    ownership: { state: "inherit", owners: [NETOPS, SECURITY], origin: { type: "node" } },
  },
  { source: null, ownership: NOTHING_FOUND },
  {
    source: POOL_ASN,
    ownership: {
      state: "inherit",
      owners: [ROUTING],
      origin: { type: "profile", label: "Edge router defaults" },
    },
  },
  {
    source: null,
    ownership: { state: "own", owners: [ANA, NETOPS, CI_BOT, SECURITY], origin: { type: "field" } },
  },
  {
    source: TEMPLATE_EDGE,
    ownership: {
      state: "inherit",
      owners: [PLATFORM],
      origin: { type: "template", label: "Edge router template" },
    },
  },
  { source: ADMIN, ownership: NO_OWNER_SET },
];

/** Mocked: the API does not return several owners or the node source yet. */
export const SCENARIOS: Scenario[] = [
  {
    name: "No owner, no source",
    field: () => ({ ownership: NOTHING_FOUND, source: null }),
    node: { ownership: NOTHING_FOUND, source: null },
  },
  {
    name: "Source, no owner",
    field: (index) => ({ ownership: NOTHING_FOUND, source: index % 2 ? ADMIN : REPO_EDGE }),
    node: { ownership: NOTHING_FOUND, source: REPO_EDGE },
  },
  {
    name: "Two owners from node",
    field: () => ({
      ownership: { state: "inherit", owners: [NETOPS, SECURITY], origin: { type: "node" } },
      source: REPO_EDGE,
    }),
    node: {
      ownership: { state: "own", owners: [NETOPS, SECURITY], origin: { type: "node" } },
      source: REPO_EDGE,
    },
  },
  {
    name: "Five owners, long names",
    field: () => ({
      ownership: {
        state: "own",
        owners: [ANA, NETOPS, CI_BOT, SECURITY, PLATFORM],
        origin: { type: "field" },
      },
      source: REPO_EDGE,
    }),
    node: {
      ownership: {
        state: "inherit",
        owners: [ANA, NETOPS, CI_BOT, SECURITY, PLATFORM],
        origin: { type: "parent", label: "fra01-pod-a" },
      },
      source: REPO_EDGE,
    },
  },
  {
    name: "From profile or template",
    field: (index) =>
      index % 2
        ? {
            source: TEMPLATE_EDGE,
            ownership: {
              state: "inherit",
              owners: [PLATFORM],
              origin: { type: "template", label: "Edge router template" },
            },
          }
        : {
            source: PROFILE_EDGE,
            ownership: {
              state: "inherit",
              owners: [ROUTING, SECURITY],
              origin: { type: "profile", label: "Edge router defaults" },
            },
          },
    node: {
      ownership: { state: "own", owners: [PLATFORM], origin: { type: "node" } },
      source: ADMIN,
    },
  },
  {
    name: "Different case per field",
    field: (index) => MIXED_CASES[index % MIXED_CASES.length]!,
    node: {
      ownership: { state: "own", owners: [NETOPS, SECURITY], origin: { type: "node" } },
      source: REPO_EDGE,
    },
  },
];
