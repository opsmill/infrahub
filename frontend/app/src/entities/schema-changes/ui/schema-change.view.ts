import {
  SchemaChangeApplicationType,
  SchemaChangeSource,
  SchemaChangeStepDirection,
} from "@/shared/api/graphql/generated/types";
import type { BadgeProps } from "@/shared/components/ui/badge";

import type { SchemaChangeApplication } from "@/entities/schema-changes/domain/model/schema-change";

export type StatusTone = NonNullable<BadgeProps["variant"]>;

const STATUS_TONE: Record<string, StatusTone> = {
  APPLIED: "green",
  PASSED: "green",
  FAILED: "red",
  ERROR: "red",
  REFUSED: "red",
  ROLLED_BACK: "warning",
  CANCELLED: "warning",
  RUNNING: "blue",
  WAITING: "gray",
  PLANNED: "gray",
  STAGED: "gray",
  NOT_REACHED: "gray",
  SKIPPED: "gray",
};

/** Turns an API enum value such as ROLLED_BACK into words such as "Rolled back". */
export function formatEnumValue(value: string): string {
  const words = value.toLowerCase().replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function getStatusTone(status: string): StatusTone {
  return STATUS_TONE[status] ?? "gray";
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
