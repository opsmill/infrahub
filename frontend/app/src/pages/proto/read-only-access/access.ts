import type { Owner, Ownership } from "../metadata-popover/data";

/** The decision that `node_metadata { permissions { update fields { field update } } }` returns. */
export type Decision = "ALLOW" | "ALLOW_DEFAULT" | "ALLOW_OTHER" | "DENY";

export type Access =
  | { canEdit: true }
  | { canEdit: false; reason: "denied" | "branch-only" | "default-only"; message: string };

const NETOPS: Owner = {
  id: "grp-netops",
  label: "Network Operations — EMEA Infrastructure Engineering",
  kind: "group",
};
const SECURITY: Owner = { id: "grp-sec", label: "Security", kind: "group" };

export const NODE_OWNERSHIP: Ownership = {
  state: "own",
  owners: [NETOPS],
  origin: { type: "node" },
};

/** Owners of each field: some set to Security, some with no owner, the rest inherit the object's owners. */
export function fieldOwnership(index: number): Ownership {
  switch (index % 3) {
    case 1:
      return { state: "own", owners: [SECURITY], origin: { type: "field" } };
    case 2:
      return { state: "none", owners: [], origin: null };
    default:
      return { state: "inherit", owners: [NETOPS], origin: { type: "node" } };
  }
}

/**
 * What the backend would return for a user who is a member of Network Operations.
 * `kind` is the decision of the kind's permission report, which the page already loads.
 */
export type AccessScenario = {
  name: string;
  kind: Decision;
  node: Decision;
  field: (index: number) => Decision;
};

export const ACCESS_SCENARIOS: AccessScenario[] = [
  { name: "Role can't edit", kind: "DENY", node: "DENY", field: () => "DENY" },
  {
    name: "Owned objects only",
    kind: "ALLOW",
    node: "ALLOW",
    field: (index) => (fieldOwnership(index).state === "inherit" ? "ALLOW" : "DENY"),
  },
  {
    name: "Objects without owners",
    kind: "ALLOW",
    node: "DENY",
    field: (index) => (fieldOwnership(index).state === "none" ? "ALLOW" : "DENY"),
  },
  {
    name: "Only in a branch",
    kind: "ALLOW_OTHER",
    node: "ALLOW_OTHER",
    field: () => "ALLOW_OTHER",
  },
  { name: "Can edit all", kind: "ALLOW", node: "ALLOW", field: () => "ALLOW" },
];

export function resolveAccess({
  decision,
  subject,
  isDefaultBranch,
}: {
  decision: Decision;
  subject: string;
  isDefaultBranch: boolean;
}): Access {
  switch (decision) {
    case "ALLOW":
      return { canEdit: true };
    case "ALLOW_OTHER":
      return isDefaultBranch
        ? {
            canEdit: false,
            reason: "branch-only",
            message: `You can edit ${subject} only in a branch.`,
          }
        : { canEdit: true };
    case "ALLOW_DEFAULT":
      return isDefaultBranch
        ? { canEdit: true }
        : {
            canEdit: false,
            reason: "default-only",
            message: `You can edit ${subject} only in the default branch.`,
          };
    case "DENY":
      return {
        canEdit: false,
        reason: "denied",
        message: `You don't have permission to edit ${subject}.`,
      };
  }
}
