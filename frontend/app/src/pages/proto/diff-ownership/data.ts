import type {
  DiffConflict,
  DiffNode,
  DiffProperty,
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

type ProtoProperty = DiffProperty & { previous_label?: string | null; new_label?: string | null };

const listProperty = (
  type: Extract<PropertyType, "HAS_OWNER" | "HAS_SOURCE">,
  previous: ListState,
  next: ListState,
  options: { previousHasDeleted?: boolean; conflictOnBase?: Party[] } = {}
): ProtoProperty => {
  const isSource = type === "HAS_SOURCE";
  return {
    property_type: type,
    previous_value: listValue(previous, options.previousHasDeleted),
    previous_label: listLabel(previous, options.previousHasDeleted, isSource),
    new_value: listValue(next),
    new_label: listLabel(next, false, isSource),
    status: previous === "absent" ? "ADDED" : "UPDATED",
    last_changed_at: "2026-11-28T14:02:11+00:00",
    path_identifier: null,
    conflict: options.conflictOnBase
      ? ({
          uuid: "c0ffee00-0000-4000-8000-000000000001",
          base_branch_action: "UPDATED",
          base_branch_changed_at: "2026-11-29T09:12:40+00:00",
          base_branch_value: listValue(options.conflictOnBase),
          diff_branch_action: "UPDATED",
          diff_branch_changed_at: "2026-11-28T14:02:11+00:00",
          diff_branch_value: listValue(next),
          selected_branch: null,
          base_branch_label: listLabel(options.conflictOnBase),
          diff_branch_label: listLabel(next),
        } as unknown as DiffConflict)
      : null,
  };
};

const valueProperty = (previous: string | null, next: string): ProtoProperty => ({
  property_type: "HAS_VALUE",
  previous_value: previous ?? "NULL",
  new_value: next,
  status: previous === null ? "ADDED" : "UPDATED",
  last_changed_at: "2026-11-28T14:02:11+00:00",
  path_identifier: null,
  conflict: null,
});

const attribute = (name: string, properties: ProtoProperty[]) => {
  const conflict = properties.find((p) => p.conflict)?.conflict ?? null;
  return {
    uuid: `${name}-attr`,
    name,
    properties,
    path_identifier: null,
    contains_conflict: !!conflict,
    conflict: null,
    status: properties[0]?.status ?? "UPDATED",
  };
};

let nextId = 0;

const node = (
  kind: string,
  label: string,
  attributes: ReturnType<typeof attribute>[],
  status: "ADDED" | "UPDATED" = "UPDATED"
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
    relationships: [],
  } as unknown as DiffNode;
};

export type Case = { title: string; node: DiffNode };

/** One change per case, from the most common to the least common (an estimate, not measured). */
export const CASES: Case[] = [
  {
    title: "New device created with owners and a source",
    node: node(
      "InfraDevice",
      "atl1-leaf-02",
      [
        attribute("name", [valueProperty(null, "atl1-leaf-02")]),
        attribute("node_metadata__owners", [listProperty("HAS_OWNER", "absent", [NET_ENG])]),
        attribute("node_metadata__sources", [listProperty("HAS_SOURCE", "absent", [REPO])]),
      ],
      "ADDED"
    ),
  },
  {
    title: "Device handed over to another team",
    node: node("InfraDevice", "atl1-edge-01", [
      attribute("node_metadata__owners", [listProperty("HAS_OWNER", [EMEA_OPS], [NET_ENG])]),
    ]),
  },
  {
    title: "Co-owner added to a device",
    node: node("InfraDevice", "atl1-edge-02", [
      attribute("node_metadata__owners", [
        listProperty("HAS_OWNER", [NET_ENG], [NET_ENG, SEC_BOARD]),
      ]),
    ]),
  },
  {
    title: "Value and owners changed on the same attribute",
    node: node("InfraDevice", "atl1-edge-03", [
      attribute("description", [
        valueProperty(
          "Edge router",
          "Edge router for Atlanta DC1, cage 4, rack 12 (replaces atl1-edge-old-01)"
        ),
        listProperty("HAS_OWNER", null, [NOC]),
      ]),
    ]),
  },
  {
    title: "Attribute gets its own owners instead of inheriting",
    node: node("InfraDevice", "atl1-edge-04", [
      attribute("status", [listProperty("HAS_OWNER", null, [NOC])]),
    ]),
  },
  {
    title: "Relationship gets its own owners",
    node: node("InfraDevice", "atl1-edge-05", [
      attribute("interfaces__owners", [listProperty("HAS_OWNER", null, [NET_ENG, NOC])]),
    ]),
  },
  {
    title: "Source added to a device",
    node: node("InfraDevice", "atl1-edge-06", [
      attribute("node_metadata__sources", [listProperty("HAS_SOURCE", [REPO], [REPO, PROFILE])]),
    ]),
  },
  {
    title: "Owner removed from a device",
    node: node("InfraDevice", "atl1-edge-07", [
      attribute("node_metadata__owners", [
        listProperty("HAS_OWNER", [NET_ENG, SEC_BOARD], [NET_ENG]),
      ]),
    ]),
  },
  {
    title: "Attribute goes back to inheriting owners",
    node: node("InfraDevice", "atl1-edge-08", [
      attribute("role", [listProperty("HAS_OWNER", [ALICE], null)]),
    ]),
  },
  {
    title: "Profile gives owners to the devices that use it",
    node: node("ProfileInfraDevice", "Edge router standard", [
      attribute("node_metadata__target_owners", [listProperty("HAS_OWNER", null, [NET_ENG])]),
    ]),
  },
  {
    title: "Object template gives owners to a field of the devices created from it",
    node: node("TemplateInfraDevice", "Edge router template", [
      attribute("interfaces__target_owners", [listProperty("HAS_OWNER", null, [EMEA_OPS])]),
    ]),
  },
  {
    title: "Attribute set to have no owner",
    node: node("InfraDevice", "atl1-edge-09", [
      attribute("status", [listProperty("HAS_OWNER", [ALICE], [])]),
    ]),
  },
  {
    title: "Device with many owners",
    node: node("InfraDevice", "atl1-core-01", [
      attribute("node_metadata__owners", [
        listProperty(
          "HAS_OWNER",
          [NET_ENG, EMEA_OPS, SEC_BOARD, NOC, CAB],
          [NET_ENG, EMEA_OPS, APAC_OPS, NOC, PLATFORM, CAB, CONTRACTORS, AUTOMATION, ALICE]
        ),
      ]),
    ]),
  },
  {
    title: "Owner that the branch deleted replaced",
    node: node("InfraDevice", "atl1-edge-10", [
      attribute("node_metadata__owners", [
        listProperty("HAS_OWNER", [], [NET_ENG], { previousHasDeleted: true }),
      ]),
    ]),
  },
  {
    title: "Same owners, no longer a copy from the object template",
    node: node("InfraDevice", "atl1-edge-11", [
      attribute("type", [listProperty("HAS_OWNER", [NET_ENG], [NET_ENG])]),
    ]),
  },
  {
    title: "Owners also changed on main (conflict)",
    node: node("InfraDevice", "atl1-edge-12", [
      attribute("name", [
        listProperty("HAS_OWNER", [NET_ENG], [PLATFORM], { conflictOnBase: [SEC_BOARD] }),
      ]),
    ]),
  },
];

export const NODES = CASES.map((item) => item.node);
