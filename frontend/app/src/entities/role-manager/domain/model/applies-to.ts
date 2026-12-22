export const APPLIES_TO_ATTRIBUTE = "applies_to";

export const objectPermissionAppliesTo = [
  {
    value: "all_objects",
    label: "All nodes",
    description: "Every node of the kind, whatever its owners. Existing permissions use this.",
  },
  {
    value: "owned_objects",
    label: "Nodes their groups own",
    description: "Nodes whose owners include the account or one of its account groups.",
  },
  {
    value: "objects_without_owners",
    label: "Nodes without owners",
    description: "Nodes that no account or account group owns.",
  },
];
