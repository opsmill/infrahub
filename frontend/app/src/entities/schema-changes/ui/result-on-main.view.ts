import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { pluralize } from "@/shared/utils/string";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeMigration } from "@/entities/schema-changes/domain/model/schema-change";
import {
  type DataEffect,
  DELETED_UNITS,
} from "@/entities/schema-changes/domain/model/staged-schema-change";
import type {
  MergeOutcome,
  MergeOutcomeCount,
} from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import { getOperationOutcome } from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import {
  countResultFailedValidations,
  isEveryItemRead,
  type MergeCheckState,
  type MergeStop,
  type OperationOnMain,
  type RevisionOnMain,
  type RevisionOnMainState,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { getDataEffect } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import type { StatusLook } from "@/entities/schema-changes/ui/schema-change.view";

const WOULD_FAIL_LOOK: StatusLook = { icon: "mdi:close-circle-outline", tone: "danger" };
const PASSES_LOOK: StatusLook = { icon: "mdi:check-circle-outline", tone: "success" };
const NOT_CHECKED_LOOK: StatusLook = { icon: "mdi:minus-circle-outline", tone: "muted" };
const CHECKING_LOOK: StatusLook = { icon: "mdi:progress-clock", tone: "info" };

export const REVISION_ON_MAIN_LOOK: Record<RevisionOnMainState, StatusLook> = {
  CHECKING: CHECKING_LOOK,
  NOT_CHECKED: NOT_CHECKED_LOOK,
  REFUSED: WOULD_FAIL_LOOK,
  WOULD_FAIL: WOULD_FAIL_LOOK,
  LEFT_OUT: { icon: "mdi:debug-step-over", tone: "muted" },
  PASSES: PASSES_LOOK,
};

export const MERGE_CHECK_LOOK: Record<MergeCheckState, StatusLook> = {
  NOT_CHECKED: NOT_CHECKED_LOOK,
  CHECKING: CHECKING_LOOK,
  CHECK_FAILED: WOULD_FAIL_LOOK,
  REFUSED: WOULD_FAIL_LOOK,
  WOULD_FAIL: WOULD_FAIL_LOOK,
  PARTLY_READ: { icon: "mdi:alert-outline", tone: "warning" },
  PASSES: PASSES_LOOK,
};

export const OUT_OF_DATE_LOOK: StatusLook = { icon: "mdi:alert-outline", tone: "warning" };

/** Keeps a count with its unit when the line wraps. */
const NO_BREAK_SPACE = "\u00a0";

/** A number of failed validations, such as "3 failed validations", kept on one line. */
function getFailedValidationsText(count: number): string {
  return pluralize(count, "failed validation").replace(" ", NO_BREAK_SPACE);
}

/** What the merge into the default branch would do with a revision, in a few words. */
export function getRevisionOnMainText({ state, failedValidations }: RevisionOnMain, main: string) {
  switch (state) {
    case "CHECKING":
      return `Checking against ${main}…`;
    case "NOT_CHECKED":
      return `Not checked against ${main}`;
    case "REFUSED":
      return `Blocked on ${main}`;
    case "WOULD_FAIL":
      return failedValidations > 0
        ? `Would fail on ${main} · ${getFailedValidationsText(failedValidations)}`
        : `Would fail on ${main}`;
    case "LEFT_OUT":
      return `Left out on ${main}`;
    case "PASSES":
      return `Schema revision passes on ${main}`;
  }
}

/** What the merge into the default branch would do with an operation, in a few words and their colour. */
export function getOperationOnMainText(
  onMain: OperationOnMain,
  main: string
): { text: string; className: string } {
  switch (onMain.state) {
    case "NOT_CHECKED":
      return { text: `not checked against ${main}`, className: "text-foreground-muted" };
    case "WOULD_FAIL":
      return {
        text:
          onMain.failedValidations.length > 0
            ? `${pluralize(onMain.failedValidations.length, "validation")} would fail on ${main}`
            : `would fail on ${main}`,
        className: "text-danger",
      };
    case "LEFT_OUT":
      return { text: `left out on ${main}`, className: "text-foreground-muted" };
    case "PASSES": {
      const outcome = getOperationOutcome(onMain);
      if (outcome === "WOULD_DELETE_DATA") {
        return { text: `would delete data on ${main}`, className: "text-warning-strong" };
      }
      if (outcome === "WOULD_CHANGE_DATA") {
        const { changedNodes, isLowerBound } = getDataEffect(
          onMain.migrations.map(({ migration }) => migration)
        );
        return {
          text: `would change ${isLowerBound ? "at least " : ""}${pluralize(changedNodes, "object")} on ${main}`,
          className: "text-foreground-muted",
        };
      }
      if (outcome === "DATA_NOT_COUNTED") {
        return {
          text: `passes on ${main}, its data changes not counted`,
          className: "text-foreground-muted",
        };
      }
      return { text: `passes on ${main}`, className: "text-success" };
    }
  }
}

/** The result of the whole merge into the default branch, in one line. */
export function getMergeCheckTitle(
  state: MergeCheckState,
  result: BeforeMergeResult | null,
  main: string
): string {
  switch (state) {
    case "NOT_CHECKED":
      return `Not checked against ${main}`;
    case "CHECKING":
      return result?.status === SchemaChangeImpactStatus.WAITING
        ? `Waiting for a worker to check the merge into ${main}…`
        : `Checking the merge into ${main}…`;
    case "CHECK_FAILED":
      return `The pre-merge schema checks for ${main} could not finish`;
    case "REFUSED":
      return result?.out_of_date
        ? `The last check blocked the merge into ${main}`
        : `Merge into ${main} is blocked`;
    case "WOULD_FAIL": {
      const failed = result ? countResultFailedValidations(result) : 0;
      return failed > 0
        ? `Merging into ${main} would fail · ${result && !isEveryItemRead(result) ? "at least " : ""}${getFailedValidationsText(failed)}`
        : `Merging into ${main} would fail`;
    }
    case "PARTLY_READ":
      return `Could not load all pre-merge schema check results for ${main}`;
    case "PASSES":
      return `Merging into ${main} passes`;
  }
}

/** The words after the number of operations with an outcome, which read the same for one operation and for several. */
export const MERGE_OUTCOME_LABEL: Record<MergeOutcome, string> = {
  WOULD_FAIL: "would fail",
  WOULD_DELETE_DATA: "would delete data",
  WOULD_CHANGE_DATA: "would change data",
  DATA_NOT_COUNTED: "not counted",
  NO_DATA_CHANGE: "with no data change",
  NOT_CHECKED: "not checked",
  LEFT_OUT: "left out",
};

/** The colour of each outcome in the rebase and merge panels. */
export const MERGE_OUTCOME_FILL: Record<MergeOutcome, string> = {
  WOULD_FAIL: "bg-danger",
  WOULD_DELETE_DATA: "bg-warning",
  WOULD_CHANGE_DATA: "bg-info",
  DATA_NOT_COUNTED: "bg-border",
  NO_DATA_CHANGE: "bg-border-strong",
  NOT_CHECKED: "border border-border-strong border-dashed",
  LEFT_OUT: "border border-border-strong",
};

export const MERGE_OUTCOME_TEXT: Record<MergeOutcome, string> = {
  WOULD_FAIL: "text-danger",
  WOULD_DELETE_DATA: "text-warning-strong",
  WOULD_CHANGE_DATA: "text-info",
  DATA_NOT_COUNTED: "text-foreground-muted",
  NO_DATA_CHANGE: "text-foreground-muted",
  NOT_CHECKED: "text-foreground-muted",
  LEFT_OUT: "text-foreground-muted",
};

/** The version of the schema change where the merge would stop, such as "00029", or null when the step has none. */
export function getMergeStopVersion({ step }: MergeStop): string | null {
  const version = step.schema_change?.version;
  return version === null || version === undefined ? null : formatSchemaChangeVersion(version);
}

/** The place of the schema change where the merge would stop, such as "5 of 6", or "schema change 5" without a total. */
export function getMergeStopPlace({ place }: MergeStop, total: number | null): string {
  return total === null ? `schema change ${place}` : `${place} of ${total}`;
}

/** The events after which the API marks a check of the merge out of date, for the explanation of the out-of-date notice. */
export function getOutOfDateReasons(here: string, mainBranchName: string): string[] {
  const subject = here.charAt(0).toUpperCase() + here.slice(1);
  return [
    `The schema of ${here} or ${mainBranchName} changed`,
    `${subject} was rebased`,
    `A schema was staged or discarded on ${here}`,
    "The branch selected for a schema conflict changed",
  ];
}

/** Why pressing the button started no new check of the merge. */
export function getCheckNotStartedReason(here: string): string {
  return `A check of ${here} is already waiting or running, or ${here} is merging.`;
}

/** What the check left after the schema change where the merge would stop, or null when it checked all of them. */
export function getNotCheckedAfterText({ notCheckedAfter }: MergeStop): string | null {
  if (notCheckedAfter === 0) return null;
  return `${pluralize(notCheckedAfter, "schema revision")} after it ${notCheckedAfter === 1 ? "isn't" : "aren't"} checked`;
}

/** The name of an operation group: its operations and their outcome. */
export function getSectionName(count: MergeOutcomeCount): string {
  return `${pluralize(count.operationCount, "operation")} ${MERGE_OUTCOME_LABEL[count.outcome]}`;
}

/** What an operation group adds to its name: failed validations, migrations and schema changes. */
export function getSectionDetail(count: MergeOutcomeCount): string {
  return [
    count.failedValidationCount > 0 && pluralize(count.failedValidationCount, "failed validation"),
    count.migrationCount > 0 && pluralize(count.migrationCount, "migration"),
    pluralize(count.stepCount, "schema revision"),
  ]
    .filter(Boolean)
    .join(" · ");
}

/** What planned migrations would do to the data, in a few words; null when they would change nothing and every one is counted. */
export function getDataEffectText(
  { changedNodes, deleted, isLowerBound }: DataEffect,
  migrations: Pick<SchemaChangeMigration, "kind_counts">[]
): string | null {
  const uncounted = migrations.filter(({ kind_counts }) => kind_counts === null).length;
  const parts = [
    changedNodes > 0 &&
      `would change ${isLowerBound ? "at least " : ""}${pluralize(changedNodes, "object")}`,
    ...DELETED_UNITS.map(
      (unit) =>
        deleted[unit] > 0 &&
        `would delete ${uncounted ? "at least " : ""}${pluralize(deleted[unit], unit)}`
    ),
    uncounted > 0 && `${pluralize(uncounted, "migration")} not counted`,
  ].filter(Boolean);
  return parts.length > 0 ? parts.join(" · ") : null;
}

export function getMergeDataNotice(result: BeforeMergeResult | null) {
  if (result?.status !== SchemaChangeImpactStatus.DONE || result.out_of_date) return null;
  if (result.data_changed === null)
    return "Could not confirm whether data changed after this check.";
  return result.data_changed
    ? "Data changed since the calculation. Check again to refresh the results."
    : null;
}
