export const APPLIES_TO_ATTRIBUTE = "applies_to";

export const objectPermissionAppliesTo = [
  {
    value: "all_objects",
    label: "All objects",
    description: "Every object of the kind, whatever its owners. Existing permissions use this.",
  },
  {
    value: "owned_objects",
    label: "Objects their groups own",
    description: "Objects whose owners include the account or one of its account groups.",
  },
  {
    value: "objects_without_owners",
    label: "Objects without owners",
    description: "Objects that no account or account group owns.",
  },
];
