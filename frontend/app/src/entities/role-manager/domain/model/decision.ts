import { PERMISSION_DECISION } from "@/entities/permission/domain/model/permission";

export const objectPermissionDecisions = [
  {
    value: PERMISSION_DECISION.DENY,
    label: "Deny everywhere",
    description: "Unless a narrower permission allows it",
  },
  {
    value: PERMISSION_DECISION.ALLOW_DEFAULT,
    label: "Allow on default branch",
    description: "Other branches need another permission",
  },
  {
    value: PERMISSION_DECISION.ALLOW_OTHER,
    label: "Allow on other branches",
    description: "Every branch except the default branch",
  },
  {
    value: PERMISSION_DECISION.ALLOW_ALL,
    label: "Allow in all branches",
    description: "The default branch and every other branch",
  },
];

export const globalPermissionDecisions = [
  {
    value: PERMISSION_DECISION.DENY,
    label: "Deny",
    description: "Even if another permission allows it",
  },
  {
    value: PERMISSION_DECISION.ALLOW_ALL,
    label: "Allow",
    description: "Unless another permission denies it",
  },
];
