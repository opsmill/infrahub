import {
  SchemaChangeApplicationType,
  type SchemaChangeLeftOutReason,
  SchemaChangeSource,
  SchemaChangeStatus,
  SchemaChangeStepDirection,
  type SchemaChangeStepStatus,
  SchemaChangeValidationResult,
} from "@/shared/api/graphql/generated/types";
import type { BadgeProps } from "@/shared/components/ui/badge";
import { pluralize } from "@/shared/utils/string";

import type {
  SchemaChangeApplication,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";
import type { OperationEffect } from "@/entities/schema-changes/domain/model/schema-operation-effect";
import type { StagedState } from "@/entities/schema-changes/domain/model/staged-schema-change";

export type StatusTone = "success" | "danger" | "warning" | "info" | "muted";

export interface StatusLook {
  icon: string;
  tone: StatusTone;
}

export const WARNING_LOOK: StatusLook = { icon: "mdi:alert-outline", tone: "warning" };

export const INVALID_STAGED_SCHEMA_ADVICE =
  "Stage the schema files again or discard the staged schema.";

const STAGED_ICON = "mdi:file-document-edit-outline";

const STATUS_LOOK: Record<string, StatusLook> = {
  APPLIED: { icon: "mdi:check-circle-outline", tone: "success" },
  PASSED: { icon: "mdi:check-circle-outline", tone: "success" },
  FAILED: { icon: "mdi:close-circle-outline", tone: "danger" },
  ERROR: { icon: "mdi:close-circle-outline", tone: "danger" },
  REFUSED: { icon: "mdi:close-circle-outline", tone: "danger" },
  ROLLED_BACK: { icon: "mdi:undo-variant", tone: "warning" },
  RUNNING: { icon: "mdi:progress-clock", tone: "info" },
  STAGED: { icon: STAGED_ICON, tone: "info" },
  WAITING: { icon: "mdi:clock-outline", tone: "muted" },
  PLANNED: { icon: "mdi:circle-outline", tone: "muted" },
  NOT_REACHED: { icon: "mdi:minus-circle-outline", tone: "muted" },
  SKIPPED: { icon: "mdi:debug-step-over", tone: "muted" },
  CANCELLED: { icon: "mdi:cancel", tone: "muted" },
  PASSES: { icon: "mdi:check-circle-outline", tone: "success" },
  WOULD_FAIL: { icon: "mdi:close-circle-outline", tone: "danger" },
  CONFLICT: { icon: "mdi:close-circle-outline", tone: "danger" },
  NOT_CHECKED: { icon: "mdi:minus-circle-outline", tone: "muted" },
};

const UNKNOWN_STATUS_LOOK: StatusLook = { icon: "mdi:help-circle-outline", tone: "muted" };

export const STATUS_TONE_TEXT: Record<StatusTone, string> = {
  success: "text-success",
  danger: "text-danger",
  warning: "text-warning",
  info: "text-info",
  muted: "text-foreground-muted",
};

// Thinner than a badge's surface, because a whole row of text sits on it.
export const STATUS_TONE_SURFACE: Record<StatusTone, string> = {
  success: "bg-success-surface/50",
  danger: "bg-danger-surface/60",
  warning: "bg-warning-surface/60",
  info: "bg-info-surface/50",
  muted: "bg-content-strong",
};

export const STATUS_TONE_BADGE: Record<StatusTone, BadgeProps["variant"]> = {
  success: "green",
  danger: "red",
  warning: "warning",
  info: "blue",
  muted: "gray",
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

export function getDirectionLabel(direction: SchemaChangeStepDirection, main: string): string {
  switch (direction) {
    case SchemaChangeStepDirection.DIRECT:
      return "This schema change ran on its own branch.";
    case SchemaChangeStepDirection.BRANCH_ON_DEFAULT:
      return `A schema revision from the branch ran on objects from ${main}.`;
    case SchemaChangeStepDirection.DEFAULT_ON_BRANCH:
      return `A schema revision from ${main} ran on objects from the branch.`;
  }
}

export function getPreMergeRevisionLabel(status: SchemaChangeStepStatus): string {
  if (status === "CONFLICT") return "Blocked";
  if (status === "SKIPPED") return "Left out";
  return formatEnumValue(status);
}

export function getLeftOutReason(reason: SchemaChangeLeftOutReason, main: string): string {
  switch (reason) {
    case "ALREADY_REMOVED_ON_DEFAULT_BRANCH":
      return `This element was already removed on ${main}.`;
    case "ALREADY_REMOVED_ON_BRANCH":
      return "This element was already removed on the branch.";
    case "REMOVED_ON_DEFAULT_BRANCH":
      return `The element this operation changes was removed on ${main}.`;
    case "REMOVED_ON_BRANCH":
      return "The element this operation changes was removed on the branch.";
    case "ALREADY_EXISTS_ON_DEFAULT_BRANCH":
      return `This element already exists on ${main}.`;
    case "ALREADY_EXISTS_ON_BRANCH":
      return "This element already exists on the branch.";
    case "ADDED_AND_REMOVED_ON_BRANCH":
      return "The branch adds this element, then removes it in a later schema revision.";
    case "ADDED_AND_REMOVED_ON_DEFAULT_BRANCH":
      return `The element was added on ${main}, then removed in a later schema revision.`;
    case "INCLUDED_IN_ADDITION":
      return "The element is added with its new name, so the rename is unnecessary.";
    case "CONFLICT_RESOLVED_FOR_DEFAULT_BRANCH":
      return `The conflict was resolved in favor of ${main}.`;
    case "CONFLICT_RESOLVED_FOR_BRANCH":
      return "The conflict was resolved in favor of the branch.";
  }
}

export function getApplicationTitle(
  application: Pick<SchemaChangeApplication, "type" | "branch" | "source_branch">
): string {
  if (application.type === SchemaChangeApplicationType.MERGE && application.source_branch) {
    return `Merge of ${application.source_branch} into ${application.branch}`;
  }
  return `${formatEnumValue(application.type)} on ${application.branch}`;
}

const ATTRIBUTE_OPTIONAL_UPDATE = "attribute.optional.update";
const OPTIONAL_ATTRIBUTE_PATH = /^schema\/[^/]+\/([^/]+)\/optional$/;

export function getMissingRequiredAttribute(validation: SchemaChangeValidation) {
  if (
    validation.result !== SchemaChangeValidationResult.FAILED ||
    validation.constraint_name !== ATTRIBUTE_OPTIONAL_UPDATE
  )
    return;
  return OPTIONAL_ATTRIBUTE_PATH.exec(validation.path)?.[1];
}

// The migration names that the backend registers, in words; any other name shows as it is.
const MIGRATION_LABEL: Record<string, string> = {
  "node.attribute.add": "Add attribute",
  "node.attribute.remove": "Remove attribute",
  "node.relationship.remove": "Remove relationship",
  "node.remove": "Remove kind",
  "node.inherit_from.update": "Change inherited generics",
  "node.name.update": "Rename kind",
  "node.namespace.update": "Change namespace",
  "node.uniqueness_constraints.update": "Change uniqueness constraints",
  "attribute.name.update": "Rename attribute",
  "attribute.kind.update": "Change attribute kind",
  [ATTRIBUTE_OPTIONAL_UPDATE]: "Make attribute mandatory or optional",
  "attribute.unique.update": "Change uniqueness requirement",
  "attribute.read_only.update": "Change read-only",
};

/** Why a validation lists fewer failing objects than it counts, for the objects that the API leaves out. */
export function getHiddenFailingObjectsText(hiddenCount: number): string {
  return `${pluralize(hiddenCount, "object")} not listed: you can't view their kind, they no longer exist, or their kind was removed from the schema`;
}

export function getMigrationLabel(migrationName: string): string {
  return MIGRATION_LABEL[migrationName] ?? migrationName;
}

/** Whether the effects of a schema change on the data happened, or would happen when a staged one is applied. */
export type EffectTense = "PAST" | "PLANNED";

export function getEffectTense(status: SchemaChangeStatus): EffectTense {
  return status === SchemaChangeStatus.STAGED ? "PLANNED" : "PAST";
}

export const EFFECT_TITLE: Record<EffectTense, Record<OperationEffect, string>> = {
  PAST: {
    FAILED: "Failed in at least one attempt",
    DELETED_DATA: "Removal operations with migrations",
    CHANGED_DATA: "Other operations with migrations",
    NO_DATA_CHANGE: "No data change",
    DATA_NOT_COUNTED: "Not counted",
    NO_MIGRATION: "No migration",
  },
  PLANNED: {
    FAILED: "Would fail",
    DELETED_DATA: "Would delete data",
    CHANGED_DATA: "Would change data",
    NO_DATA_CHANGE: "No data change",
    DATA_NOT_COUNTED: "Not counted",
    NO_MIGRATION: "No migration",
  },
};

export const EFFECT_DOT: Record<OperationEffect, string> = {
  FAILED: "bg-danger",
  DELETED_DATA: "bg-warning",
  CHANGED_DATA: "bg-info",
  NO_DATA_CHANGE: "bg-border-strong",
  DATA_NOT_COUNTED: "bg-border-strong",
  NO_MIGRATION: "bg-border-strong",
};

/** The ID of the heading of a group of operations, which the summary links to. */
export function getEffectGroupTitleId(effect: OperationEffect): string {
  return `schema-change-operations-${effect}`;
}

/** The ID of the button of an operation's row, which the overview of the merge scrolls to. */
export function getOperationRowId(position: number): string {
  return `schema-change-operation-row-${position}`;
}

/** The ID of the card of a step, which the summary links to. */
export function getStepCardId(stepId: string): string {
  return `schema-change-step-${stepId}`;
}

const FAILED_LOOK: StatusLook = { icon: "mdi:close-circle-outline", tone: "danger" };
const RUNNING_LOOK: StatusLook = { icon: "mdi:progress-clock", tone: "info" };

export const STAGED_STATE_LOOK: Record<StagedState, StatusLook> = {
  APPLYING: RUNNING_LOOK,
  APPLY_FAILED: FAILED_LOOK,
  NOT_CALCULATED: { icon: STAGED_ICON, tone: "muted" },
  CALCULATING: RUNNING_LOOK,
  IMPACT_FAILED: FAILED_LOOK,
  INVALID: FAILED_LOOK,
  OUT_OF_DATE: WARNING_LOOK,
  WOULD_FAIL: FAILED_LOOK,
  READY: { icon: "mdi:check-circle-outline", tone: "success" },
};

/** The word for one item, or for several of them, to follow a number that is set apart. */
export function plural(count: number, word: string): string {
  return count === 1 ? word : `${word}s`;
}
