export type OwnerKind = "account" | "group";
export type Owner = { id: string; label: string; kind: OwnerKind };

export type SourceKind = "account" | "repository" | "profile" | "template" | "number-pool";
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

/** What the API returns for each peer link: `relationship_metadata` and `properties.source`. */
export type LinkInfo = {
  createdAt: string;
  createdBy: string;
  updatedAt: string;
  updatedBy: string;
  source: Source | null;
};

export type Scenario = {
  name: string;
  /** The owners and sources of the relationship itself, returned once for all peers. */
  ownership: Ownership;
  sources: Source[];
  link: (index: number) => LinkInfo;
};

const NETOPS: Owner = {
  id: "grp-netops",
  label: "Network Operations — EMEA Infrastructure Engineering",
  kind: "group",
};
const SECURITY: Owner = { id: "grp-sec", label: "Security", kind: "group" };
const ANA: Owner = { id: "acc-ana", label: "Ana Lucía Fernández-Villanueva", kind: "account" };
const CI_BOT: Owner = { id: "acc-ci", label: "ci-bot", kind: "account" };
const PLATFORM: Owner = { id: "grp-platform", label: "Platform engineering", kind: "group" };

const REPO_EDGE: Source = {
  id: "repo-edge",
  label: "infrahub-demo-edge-configuration-and-topology",
  kind: "repository",
};
const ADMIN: Source = { id: "acc-admin", label: "admin", kind: "account" };
const PROFILE_EDGE: Source = { id: "profile-edge", label: "Edge router defaults", kind: "profile" };
const TEMPLATE_EDGE: Source = {
  id: "template-edge",
  label: "Edge router template",
  kind: "template",
};

const AUTHORS = ["admin", "ci-bot", "Ana Lucía Fernández-Villanueva"];
const HOUR = 60 * 60 * 1000;
const NOW = Date.now();

function link(index: number, source: Source | null): LinkInfo {
  return {
    createdAt: new Date(NOW - (index * 31 + 240) * HOUR).toISOString(),
    createdBy: AUTHORS[(index + 1) % AUTHORS.length]!,
    updatedAt: new Date(NOW - (index * 7 + 3) * HOUR).toISOString(),
    updatedBy: AUTHORS[index % AUTHORS.length]!,
    source,
  };
}

const MIXED_SOURCES = [REPO_EDGE, REPO_EDGE, ADMIN, null, TEMPLATE_EDGE, PROFILE_EDGE];

/** Mocked: the API does not return the owners or sources of a relationship yet, and the tab does not query link metadata. */
export const SCENARIOS: Scenario[] = [
  {
    name: "No owner, no source",
    ownership: { state: "inherit", owners: [], origin: null },
    sources: [],
    link: (index) => link(index, null),
  },
  {
    name: "Owners and sources set on the relationship",
    ownership: { state: "own", owners: [NETOPS, SECURITY], origin: { type: "field" } },
    sources: [REPO_EDGE, ADMIN],
    link: (index) => link(index, REPO_EDGE),
  },
  {
    name: "Five owners from the node, mixed sources",
    ownership: {
      state: "inherit",
      owners: [ANA, NETOPS, CI_BOT, SECURITY, PLATFORM],
      origin: { type: "node" },
    },
    sources: [REPO_EDGE, ADMIN, PROFILE_EDGE, TEMPLATE_EDGE],
    link: (index) => link(index, MIXED_SOURCES[index % MIXED_SOURCES.length]!),
  },
  {
    name: "Owner and source from a template",
    ownership: {
      state: "inherit",
      owners: [PLATFORM],
      origin: { type: "template", label: "Edge router template" },
    },
    sources: [TEMPLATE_EDGE],
    link: (index) => link(index, TEMPLATE_EDGE),
  },
  {
    name: "No owner set on purpose",
    ownership: { state: "none", owners: [], origin: null },
    sources: [ADMIN],
    link: (index) => link(index, ADMIN),
  },
];
