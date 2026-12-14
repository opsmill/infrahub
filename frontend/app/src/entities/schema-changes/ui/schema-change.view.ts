import {
  SchemaChangeApplicationType,
  SchemaChangeSource,
  SchemaChangeStepDirection,
} from "@/shared/api/graphql/generated/types";

import type { SchemaChangeApplication } from "@/entities/schema-changes/domain/model/schema-change";

type StatusTone = "success" | "danger" | "warning" | "info" | "muted";

interface StatusLook {
  icon: string;
  tone: StatusTone;
}

const STATUS_LOOK: Record<string, StatusLook> = {
  APPLIED: { icon: "mdi:check-circle-outline", tone: "success" },
  PASSED: { icon: "mdi:check-circle-outline", tone: "success" },
  FAILED: { icon: "mdi:close-circle-outline", tone: "danger" },
  ERROR: { icon: "mdi:close-circle-outline", tone: "danger" },
  REFUSED: { icon: "mdi:close-circle-outline", tone: "danger" },
  ROLLED_BACK: { icon: "mdi:undo-variant", tone: "warning" },
  RUNNING: { icon: "mdi:progress-clock", tone: "info" },
  STAGED: { icon: "mdi:tray-arrow-down", tone: "info" },
  WAITING: { icon: "mdi:clock-outline", tone: "muted" },
  PLANNED: { icon: "mdi:circle-outline", tone: "muted" },
  NOT_REACHED: { icon: "mdi:minus-circle-outline", tone: "muted" },
  SKIPPED: { icon: "mdi:debug-step-over", tone: "muted" },
  CANCELLED: { icon: "mdi:cancel", tone: "muted" },
};

const UNKNOWN_STATUS_LOOK: StatusLook = { icon: "mdi:help-circle-outline", tone: "muted" };

export const STATUS_TONE_TEXT: Record<StatusTone, string> = {
  success: "text-success",
  danger: "text-danger",
  warning: "text-warning-strong",
  info: "text-info",
  muted: "text-foreground-muted",
};

export function getStatusLook(status: string): StatusLook {
  return STATUS_LOOK[status] ?? UNKNOWN_STATUS_LOOK;
}

/** Turns an API enum value such as ROLLED_BACK into words such as "Rolled back". */
export function formatEnumValue(value: string): string {
  const words = value.toLowerCase().replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const SOURCE_LABEL: Record<SchemaChangeSource, string> = {
  [SchemaChangeSource.USER]: "User",
  [SchemaChangeSource.CORE_SCHEMA_UPDATE]: "Core schema update",
  [SchemaChangeSource.UPGRADE]: "Upgrade",
};

export function getSourceLabel(source: SchemaChangeSource): string {
  return SOURCE_LABEL[source];
}

const DIRECTION_LABEL: Record<SchemaChangeStepDirection, string> = {
  [SchemaChangeStepDirection.DIRECT]: "Applied to the branch that stores it",
  [SchemaChangeStepDirection.BRANCH_ON_DEFAULT]:
    "A schema change of the branch, run on the nodes of the default branch",
  [SchemaChangeStepDirection.DEFAULT_ON_BRANCH]:
    "A schema change of the default branch, run on the nodes that came from the branch",
};

export function getDirectionLabel(direction: SchemaChangeStepDirection): string {
  return DIRECTION_LABEL[direction];
}

export function getApplicationTitle(
  application: Pick<SchemaChangeApplication, "type" | "branch" | "source_branch">
): string {
  if (application.type === SchemaChangeApplicationType.MERGE && application.source_branch) {
    return `Merge of ${application.source_branch} into ${application.branch}`;
  }
  return `${formatEnumValue(application.type)} on ${application.branch}`;
}

// The migration names that the backend registers, in words; any other name shows as it is.
const MIGRATION_LABEL: Record<string, string> = {
  "node.attribute.add": "Add attribute",
  "node.attribute.remove": "Remove attribute",
  "node.relationship.remove": "Remove relationship",
  "node.remove": "Remove node kind",
  "node.inherit_from.update": "Change inherited generics",
  "node.name.update": "Rename node kind",
  "node.namespace.update": "Change namespace",
  "node.uniqueness_constraints.update": "Change uniqueness constraints",
  "attribute.name.update": "Rename attribute",
  "attribute.kind.update": "Change attribute kind",
  "attribute.optional.update": "Change optional",
  "attribute.unique.update": "Change unique",
  "attribute.read_only.update": "Change read-only",
};

export function getMigrationLabel(migrationName: string): string {
  return MIGRATION_LABEL[migrationName] ?? migrationName;
}
