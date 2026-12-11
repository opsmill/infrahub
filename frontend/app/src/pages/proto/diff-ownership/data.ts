import type {
  DiffConflict,
  DiffNode,
  DiffProperty,
  DiffRelationship,
  PropertyType,
} from "@/entities/diff/ui/node-diff/types";

export type PartyKind = "group" | "account" | "repository" | "profile";
export type Party = { id: string; label: string; kind: PartyKind };

const party = (id: string, label: string, kind: PartyKind): Party => ({ id, label, kind });

export const NET_ENG = party(
  "18ac1a4d-6e1f-4f2b-93a1-10652c0a9b01",
  "Network Engineering",
  "group"
);
export const EMEA_OPS = party(
  "1c2e7f30-4b8a-4d0e-8c11-2a7d5c9e0f42",
  "EMEA Datacenter Operations and Facilities",
  "group"
);
export const SEC_BOARD = party(
  "27f0b6d2-91c3-4e57-a2d8-5f3b8e6c1d93",
  "Security Review Board",
  "group"
);
export const NOC = party("3a9d4c81-0f2e-47b6-b5e3-c8d1f0a2b764", "NOC on-call", "group");
export const PLATFORM = party("45b7e2f9-3c1d-4a80-9e6f-d2c4b7a1e035", "Platform team", "group");
export const ALICE = party("5d03a8e4-7b2f-4c69-8d1e-f9a6c3b2d8e7", "Alice Martin", "account");
export const AUTOMATION = party(
  "6e8f1b3c-2d4a-4f57-a0c9-b1e7d6f3a2c5",
  "Platform automation (service account)",
  "account"
);
export const REPO = party(
  "7f2c9d1e-5a3b-4e86-b7d0-c4f1a8e9b3d6",
  "infrahub-demo-edge",
  "repository"
);
export const PROFILE = party(
  "8a4e2f6d-1c9b-4d73-a5e8-f0b3c7d2e1a9",
  "Edge router standard",
  "profile"
);
export const APAC_OPS = party(
  "9b1f4e7a-3c2d-4f68-a1b0-e5d7c9f2a4b8",
  "APAC Network Operations",
  "group"
);
export const CAB = party("a2c4e6f8-1b3d-4a5c-9e7f-0d2b4c6e8a1f", "Change Advisory Board", "group");
export const CONTRACTORS = party(
  "b3d5f7a9-2c4e-4b6d-8f0a-1e3c5d7f9b2a",
  "Datacenter Facilities Contractors (external, read-mostly)",
  "group"
);
/** An owner that the source branch deleted: the API labels it "deleted owner". */
export const DELETED_ID = "90d1e3f5-8b7c-4a26-9f4d-e2c6b0a8d1f3";

export const PARTIES = new Map(
  [
    NET_ENG,
    EMEA_OPS,
    SEC_BOARD,
    NOC,
    PLATFORM,
    ALICE,
    AUTOMATION,
    REPO,
    PROFILE,
    APAC_OPS,
    CAB,
    CONTRACTORS,
  ].map((p) => [p.id, p])
);

type ListState = Party[] | null | "absent";

/** The value that PR #11620 sends: null is inherit, "[]" is no owner, else a JSON list of sorted IDs. */
const listValue = (state: ListState, deleted = false) => {
  if (state === "absent" || state === null) return null;
  const ids = state.map((p) => p.id);
  if (deleted) ids.push(DELETED_ID);
  return JSON.stringify(ids.sort());
};

const listLabel = (state: ListState, deleted = false, isSource = false) => {
  if (state === "absent" || state === null) return null;
  const labels = [...state].sort((a, b) => a.id.localeCompare(b.id)).map((p) => p.label);
  if (deleted) labels.push(isSource ? "deleted source" : "deleted owner");
  return labels.length ? labels.join(", ") : null;
};

/**
 * Where the owners in effect come from, in the shape of the design doc's ownership block. The diff of PR #11620
 * does not send it: the prototype adds it to show what the page could look like.
 */
export type Lineage = {
  /** No origin: no level of the lineage gives owners. */
  origin: "PROFILE" | "TEMPLATE" | "PARENT" | "NODE" | null;
  label: string;
  owners: string[];
};

type ProtoProperty = DiffProperty & {
  previous_label?: string | null;
  new_label?: string | null;
  previous_lineage?: Lineage | null;
  new_lineage?: Lineage | null;
};

const NO_LINEAGE: Lineage = { origin: null, label: "", owners: [] };

const lineage = (origin: Lineage["origin"], label: string, owners: Party[]): Lineage => ({
  origin,
  label,
  owners: owners.map((p) => p.id),
});

const CHANGED_AT = "2026-11-28T14:02:11+00:00";

const conflictOf = (baseValue: string | null, diffValue: string | null) =>
  ({
    uuid: "c0ffee00-0000-4000-8000-000000000001",
    base_branch_action: "UPDATED",
    base_branch_changed_at: "2026-11-29T09:12:40+00:00",
    base_branch_value: baseValue,
    diff_branch_action: "UPDATED",
    diff_branch_changed_at: CHANGED_AT,
    diff_branch_value: diffValue,
    selected_branch: null,
  }) as unknown as DiffConflict;

const listProperty = (
  type: Extract<PropertyType, "HAS_OWNER" | "HAS_SOURCE">,
  previous: ListState,
  next: ListState,
  options: {
    previousHasDeleted?: boolean;
    conflictOnBase?: ListState;
    templateMark?: boolean;
    previousLineage?: Lineage;
    newLineage?: Lineage;
  } = {}
): ProtoProperty => {
  const isSource = type === "HAS_SOURCE";
  const previousValue = listValue(previous, options.previousHasDeleted);
  const newValue = listValue(next);
  return {
    property_type: type,
    previous_value: previousValue,
    previous_label: listLabel(previous, options.previousHasDeleted, isSource),
    new_value: newValue,
    new_label: listLabel(next, false, isSource),
    previous_lineage: options.previousLineage ?? null,
    new_lineage: options.newLineage ?? null,
    status: statusOf(previousValue, newValue, !!options.templateMark),
    last_changed_at: CHANGED_AT,
    path_identifier: null,
    conflict:
      options.conflictOnBase === undefined
        ? null
        : conflictOf(listValue(options.conflictOnBase), newValue),
  };
};

/** The status rule of PR #11620: a null end makes the change an addition or a removal. */
function statusOf(previousValue: string | null, newValue: string | null, templateMark: boolean) {
  if (previousValue === newValue) return templateMark ? "UPDATED" : "UNCHANGED";
  if (previousValue === null) return "ADDED";
  if (newValue === null) return "REMOVED";
  return "UPDATED";
}

/** A field source stays a single ID, as before PR #11620. */
const fieldSource = (previous: Party | null, next: Party | null): ProtoProperty => ({
  property_type: "HAS_SOURCE",
  previous_value: previous?.id ?? null,
  previous_label: previous?.label ?? null,
  new_value: next?.id ?? null,
  new_label: next?.label ?? null,
  status: statusOf(previous?.id ?? null, next?.id ?? null, false),
  last_changed_at: CHANGED_AT,
  path_identifier: null,
  conflict: null,
});

const valueProperty = (
  previous: string | null,
  next: string | null,
  options: { conflictOnBase?: string } = {}
): ProtoProperty => ({
  property_type: "HAS_VALUE",
  previous_value: previous ?? "NULL",
  new_value: next ?? "NULL",
  status:
    previous === null
      ? "ADDED"
      : next === null
        ? "REMOVED"
        : previous === next
          ? "UNCHANGED"
          : "UPDATED",
  last_changed_at: CHANGED_AT,
  path_identifier: null,
  conflict: options.conflictOnBase ? conflictOf(options.conflictOnBase, next) : null,
});

const attribute = (name: string, properties: ProtoProperty[]) => {
  const conflict = properties.some((p) => p.conflict);
  const changed = properties.find((p) => p.status !== "UNCHANGED");
  return {
    uuid: `${name}-attr`,
    name,
    properties,
    path_identifier: null,
    contains_conflict: conflict,
    conflict: null,
    status: changed?.status ?? "UNCHANGED",
  };
};

const profileElement = (label: string, status: "ADDED" | "REMOVED") => ({
  peer_id: `${label}-peer`,
  peer_label: label,
  status,
  path_identifier: "",
  conflict: null,
  contains_conflict: false,
  properties: [
    {
      property_type: "IS_RELATED" as const,
      previous_value: status === "REMOVED" ? `${label}-peer` : null,
      new_value: status === "ADDED" ? `${label}-peer` : null,
      status,
      last_changed_at: CHANGED_AT,
      path_identifier: null,
      conflict: null,
    },
  ],
});

const profilesRelationship = (removed: string, added: string): DiffRelationship => ({
  uuid: "profiles-rel",
  name: "profiles",
  label: "Profiles",
  path_identifier: null,
  contains_conflict: false,
  elements: [profileElement(removed, "REMOVED"), profileElement(added, "ADDED")],
});

const STANDARD = "Edge router standard";
const HIGH_AVAILABILITY = "Edge router high availability";
const TEMPLATE = "Edge router template";

let nextId = 0;

const node = (
  kind: string,
  label: string,
  attributes: ReturnType<typeof attribute>[],
  status: "ADDED" | "REMOVED" | "UPDATED" = "UPDATED",
  relationships: DiffRelationship[] = []
): DiffNode => {
  nextId += 1;
  return {
    uuid: `0000000${nextId}`.slice(-8) + "-0000-4000-8000-000000000000",
    kind,
    label,
    status,
    contains_conflict: attributes.some((a) => a.contains_conflict),
    conflict: null,
    path_identifier: "",
    parent: null,
    attributes,
    relationships,
  } as unknown as DiffNode;
};

export type Case = { title: string; node: DiffNode };
export type CaseGroup = { title: string; cases: Case[] };

const own = (
  name: string,
  previous: ListState,
  next: ListState,
  options: Parameters<typeof listProperty>[3] = {}
) => attribute(name, [listProperty("HAS_OWNER", previous, next, options)]);
const OWNERS = "node_metadata__owners";
const SOURCES = "node_metadata__sources";
const device = (label: string, attributes: ReturnType<typeof attribute>[]) =>
  node("InfraDevice", label, attributes);

/** Every change to owners and sources that the diff of PR #11620 can send, grouped by what holds them. */
export const GROUPS: CaseGroup[] = [
  {
    title: "Owners of a device",
    cases: [
      {
        title: "New device with owners and a source",
        node: node(
          "InfraDevice",
          "atl1-leaf-02",
          [
            attribute("name", [valueProperty(null, "atl1-leaf-02")]),
            own(OWNERS, "absent", [NET_ENG]),
            attribute(SOURCES, [listProperty("HAS_SOURCE", "absent", [REPO])]),
          ],
          "ADDED"
        ),
      },
      {
        title: "New device created from a template: owners come from the template",
        node: node(
          "InfraDevice",
          "atl1-leaf-03",
          [
            attribute("name", [valueProperty(null, "atl1-leaf-03")]),
            own(OWNERS, "absent", [NET_ENG], {
              newLineage: lineage("TEMPLATE", TEMPLATE, [NET_ENG]),
            }),
          ],
          "ADDED"
        ),
      },
      {
        title: "New device without its own owners: no owner row is shown",
        node: node(
          "InfraDevice",
          "atl1-leaf-04",
          [attribute("name", [valueProperty(null, "atl1-leaf-04")])],
          "ADDED"
        ),
      },
      {
        title: "Device owner changes to another team",
        node: device("atl1-edge-01", [own(OWNERS, [EMEA_OPS], [NET_ENG])]),
      },
      {
        title: "Device gets a second owner",
        node: device("atl1-edge-02", [own(OWNERS, [NET_ENG], [NET_ENG, SEC_BOARD])]),
      },
      {
        title: "Device loses one of its two owners",
        node: device("atl1-edge-07", [own(OWNERS, [NET_ENG, SEC_BOARD], [NET_ENG])]),
      },
      {
        title: "Device with many owners",
        node: device("atl1-core-01", [
          own(
            OWNERS,
            [NET_ENG, EMEA_OPS, SEC_BOARD, NOC, CAB],
            [NET_ENG, EMEA_OPS, APAC_OPS, NOC, PLATFORM, CAB, CONTRACTORS, AUTOMATION, ALICE]
          ),
        ]),
      },
      {
        title: "Device had owners from a profile, now has its own",
        node: device("atl1-edge-14", [
          own(OWNERS, null, [NOC], { previousLineage: lineage("PROFILE", STANDARD, [NET_ENG]) }),
        ]),
      },
      {
        title: "Device had its own owners, now uses the owners of a profile",
        node: device("atl1-edge-15", [
          own(OWNERS, [ALICE], null, { newLineage: lineage("PROFILE", STANDARD, [NET_ENG]) }),
        ]),
      },
      {
        title: "Interface had owners from its device, now has its own",
        node: node("InfraInterfaceL3", "atl1-edge-01 Ethernet1", [
          own(OWNERS, null, [NOC], {
            previousLineage: lineage("PARENT", "atl1-edge-01", [NET_ENG]),
          }),
        ]),
      },
      {
        title: "Device had no owners from anywhere, now has its own",
        node: device("atl1-edge-28", [own(OWNERS, null, [NOC], { previousLineage: NO_LINEAGE })]),
      },
      {
        title: "Device removes its own owners, and the diff does not say which owners apply now",
        node: device("atl1-edge-29", [own(OWNERS, [ALICE], null)]),
      },
      {
        title: 'Device owners replaced by "No owner"',
        node: device("atl1-edge-16", [own(OWNERS, [NET_ENG], [])]),
      },
      {
        title: 'Device had "No owner", now has owners',
        node: device("atl1-edge-17", [own(OWNERS, [], [NET_ENG])]),
      },
      {
        title: "Owner deleted on the branch, replaced by another owner",
        node: device("atl1-edge-10", [own(OWNERS, [], [NET_ENG], { previousHasDeleted: true })]),
      },
      {
        title: "Same owners, but no longer inherited from the template",
        node: device("atl1-edge-18", [
          own(OWNERS, [NET_ENG], [NET_ENG], {
            templateMark: true,
            previousLineage: lineage("TEMPLATE", TEMPLATE, [NET_ENG]),
          }),
        ]),
      },
      {
        title: "Owners inherited from the template replaced by other owners",
        node: device("atl1-edge-19", [
          own(OWNERS, [NET_ENG], [PLATFORM], {
            previousLineage: lineage("TEMPLATE", TEMPLATE, [NET_ENG]),
          }),
        ]),
      },
      {
        title: "Device deleted on the branch",
        node: node(
          "InfraDevice",
          "atl1-edge-old-01",
          [
            attribute("name", [valueProperty("atl1-edge-old-01", null)]),
            own(OWNERS, [NET_ENG, NOC], "absent"),
            attribute(SOURCES, [listProperty("HAS_SOURCE", [REPO], "absent")]),
          ],
          "REMOVED"
        ),
      },
    ],
  },
  {
    title: "Owners of an attribute or a relationship",
    cases: [
      {
        title: "Value and owners change on the same attribute",
        node: device("atl1-edge-03", [
          attribute("description", [
            valueProperty(
              "Edge router",
              "Edge router for Atlanta DC1, cage 4, rack 12 (replaces atl1-edge-old-01)"
            ),
            listProperty("HAS_OWNER", null, [NOC], {
              previousLineage: lineage("NODE", "device", [NET_ENG]),
            }),
          ]),
        ]),
      },
      {
        title: "Attribute had owners from a profile, now has its own",
        node: device("atl1-edge-04", [
          own("status", null, [NOC], { previousLineage: lineage("PROFILE", STANDARD, [NET_ENG]) }),
        ]),
      },
      {
        title: "Attribute had its own owners, now uses the owners of a profile",
        node: device("atl1-edge-08", [
          own("role", [ALICE], null, { newLineage: lineage("PROFILE", STANDARD, [NET_ENG]) }),
        ]),
      },
      {
        title: 'Attribute owners replaced by "No owner"',
        node: device("atl1-edge-09", [own("status", [ALICE], [])]),
      },
      {
        title: 'Attribute had owners from its device, now has "No owner"',
        node: device("atl1-edge-20", [
          own("role", null, [], { previousLineage: lineage("NODE", "device", [NET_ENG]) }),
        ]),
      },
      {
        title: "Relationship had owners from its device, now has its own",
        node: device("atl1-edge-05", [
          own("interfaces__owners", null, [NET_ENG, NOC], {
            previousLineage: lineage("NODE", "device", [EMEA_OPS]),
          }),
        ]),
      },
      {
        title: "Same owners on an attribute, but no longer inherited from the template",
        node: device("atl1-edge-11", [
          own("type", [NET_ENG], [NET_ENG], {
            templateMark: true,
            previousLineage: lineage("TEMPLATE", TEMPLATE, [NET_ENG]),
          }),
        ]),
      },
    ],
  },
  {
    title: "Sources of a device or an attribute",
    cases: [
      {
        title: "Device gets a second source",
        node: device("atl1-edge-06", [
          attribute(SOURCES, [listProperty("HAS_SOURCE", [REPO], [REPO, PROFILE])]),
        ]),
      },
      {
        title: "Device loses one of its two sources",
        node: device("atl1-edge-21", [
          attribute(SOURCES, [listProperty("HAS_SOURCE", [REPO, PROFILE], [REPO])]),
        ]),
      },
      {
        title: "Device had no source, now has one",
        node: device("atl1-edge-22", [
          attribute(SOURCES, [listProperty("HAS_SOURCE", null, [REPO])]),
        ]),
      },
      {
        title: "Device loses all its sources",
        node: device("atl1-edge-23", [
          attribute(SOURCES, [listProperty("HAS_SOURCE", [REPO], null)]),
        ]),
      },
      {
        title: "Source deleted on the branch, replaced by another source",
        node: device("atl1-edge-24", [
          attribute(SOURCES, [
            listProperty("HAS_SOURCE", [], [REPO], { previousHasDeleted: true }),
          ]),
        ]),
      },
      {
        title: "Attribute source changes",
        node: device("atl1-edge-25", [attribute("description", [fieldSource(REPO, AUTOMATION)])]),
      },
      {
        title: "Attribute loses its source",
        node: device("atl1-edge-26", [attribute("description", [fieldSource(REPO, null)])]),
      },
    ],
  },
  {
    title: "Owners of a profile or a template, and the owners they give",
    cases: [
      {
        title: "Profile starts giving owners to its devices",
        node: node("ProfileInfraDevice", STANDARD, [
          own("node_metadata__target_owners", null, [NET_ENG]),
        ]),
      },
      {
        title: 'Profile starts giving "No owner" to its devices',
        node: node("ProfileInfraDevice", "Edge router decommissioned", [
          own("node_metadata__target_owners", null, []),
        ]),
      },
      {
        title: "Profile changes the owners it gives to its devices",
        node: node("ProfileInfraDevice", HIGH_AVAILABILITY, [
          own("node_metadata__target_owners", [NET_ENG], [NET_ENG, NOC]),
        ]),
      },
      {
        title: "Profile stops giving owners to its devices",
        node: node("ProfileInfraDevice", "Edge router lab", [
          own("node_metadata__target_owners", [PLATFORM], null),
        ]),
      },
      {
        title: "Profile owner changes, the owners it gives stay the same",
        node: node("ProfileInfraDevice", STANDARD, [own(OWNERS, [PLATFORM], [NET_ENG])]),
      },
      {
        title: "Profile owner changes, and the owners it gives change too",
        node: node("ProfileInfraDevice", "Edge router core", [
          own(OWNERS, [PLATFORM], [NET_ENG]),
          own("node_metadata__target_owners", [NET_ENG], [NOC]),
        ]),
      },
      {
        title: "Profile changes a field: its value, its owners and the owners it gives",
        node: node("ProfileInfraDevice", "Edge router branch office", [
          attribute("description", [
            valueProperty("Branch edge router", "Branch edge router, monitored by the NOC"),
            listProperty("HAS_OWNER", [PLATFORM], [NET_ENG]),
          ]),
          own("description__target_owners", null, [NOC]),
        ]),
      },
      {
        title: "Template starts giving owners to a field of its devices",
        node: node("TemplateInfraDevice", TEMPLATE, [
          own("interfaces__target_owners", null, [EMEA_OPS]),
        ]),
      },
    ],
  },
  {
    title: "Owners change only because the profile changes",
    cases: [
      {
        title: "Device changes profile: its owners change, but no owner row is shown",
        node: node(
          "InfraDevice",
          "atl1-edge-13",
          [
            own(OWNERS, null, null, {
              previousLineage: lineage("PROFILE", STANDARD, [NET_ENG]),
              newLineage: lineage("PROFILE", HIGH_AVAILABILITY, [NET_ENG, NOC]),
            }),
          ],
          "UPDATED",
          [profilesRelationship(STANDARD, HIGH_AVAILABILITY)]
        ),
      },
    ],
  },
  {
    title: "Conflicts with main",
    cases: [
      {
        title: "Owners changed on both the branch and main",
        node: device("atl1-edge-12", [
          own("name", [NET_ENG], [PLATFORM], { conflictOnBase: [SEC_BOARD] }),
        ]),
      },
      {
        title: "Sources changed on both the branch and main",
        node: device("atl1-edge-27", [
          attribute(SOURCES, [
            listProperty("HAS_SOURCE", [REPO], [REPO, PROFILE], { conflictOnBase: [AUTOMATION] }),
          ]),
        ]),
      },
    ],
  },
];

export const NODES = GROUPS.flatMap((group) => group.cases.map((item) => item.node));
