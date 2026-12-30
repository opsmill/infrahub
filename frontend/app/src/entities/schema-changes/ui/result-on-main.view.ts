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
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getCalculationWarning } from "@/entities/schema-changes/domain/rules/impact-calculation";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { getDataEffect } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import {
  getStatusLook,
  type StatusLook,
  WARNING_LOOK,
} from "@/entities/schema-changes/ui/schema-change.view";

export const MERGE_CHECK_LOOK: Record<MergeCheckState, StatusLook> = {
  NOT_CHECKED: getStatusLook("NOT_CHECKED"),
  CHECKING: getStatusLook("RUNNING"),
  CHECK_FAILED: getStatusLook("FAILED"),
  REFUSED: getStatusLook("REFUSED"),
  WOULD_FAIL: getStatusLook("WOULD_FAIL"),
  PARTLY_READ: WARNING_LOOK,
  PASSES: getStatusLook("PASSES"),
};

/** Keeps a count with its unit when the line wraps. */
const NO_BREAK_SPACE = "\u00a0";

/** A number of failed validations, such as "3 failed validations", kept on one line. */
function getFailedValidationsText(count: number): string {
  return pluralize(count, "failed validation").replace(" ", NO_BREAK_SPACE);
}

/** What the merge into the default branch would do with a revision, in a few words. */
export function getRevisionOnMainView(
  { state, failedValidations }: RevisionOnMain,
  main: string,
  result: BeforeMergeResult | null
): StatusLook & { text: string } {
  const historical = !!getCalculationWarning(result);
  switch (state) {
    case "CHECKING":
      return { ...MERGE_CHECK_LOOK[state], text: `Checking against ${main}…` };
    case "NOT_CHECKED":
      return { ...MERGE_CHECK_LOOK[state], text: `Not checked against ${main}` };
    case "REFUSED":
      return {
        ...MERGE_CHECK_LOOK[state],
        text: historical ? `Blocked on ${main} at the last check` : `Blocked on ${main}`,
      };
    case "WOULD_FAIL": {
      const title = historical
        ? `Would have failed on ${main} at the last check`
        : `Would fail on ${main}`;
      return {
        ...MERGE_CHECK_LOOK[state],
        text: failedValidations
          ? `${title} · ${getFailedValidationsText(failedValidations)}`
          : title,
      };
    }
    case "LEFT_OUT":
      return { ...getStatusLook("SKIPPED"), text: `Left out on ${main}` };
    case "PASSES":
      return historical
        ? {
            ...MERGE_CHECK_LOOK[state],
            tone: "muted",
            text: `Would have passed on ${main} at the last check`,
          }
        : { ...MERGE_CHECK_LOOK[state], text: `Schema revision passes on ${main}` };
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
        return { text: `would delete data on ${main}`, className: "text-warning" };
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
          text: `passes on ${main} · data changes not counted`,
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
        ? `Waiting for a worker to run the pre-merge schema checks for ${main}…`
        : `Running pre-merge schema checks for ${main}…`;
    case "CHECK_FAILED":
      return `The pre-merge schema checks for ${main} could not finish`;
    case "REFUSED":
      return getCalculationWarning(result)
        ? `At the last check, the merge into ${main} was blocked`
        : `Merge into ${main} is blocked`;
    case "WOULD_FAIL": {
      const failed = result ? countResultFailedValidations(result) : 0;
      const title = getCalculationWarning(result)
        ? `At the last check, the merge into ${main} would have failed`
        : `The merge into ${main} would fail`;
      return failed > 0
        ? `${title} · ${result && !isEveryItemRead(result) ? "at least " : ""}${getFailedValidationsText(failed)}`
        : title;
    }
    case "PARTLY_READ":
      return `Could not load all pre-merge schema check results for ${main}`;
    case "PASSES":
      return getCalculationWarning(result)
        ? `At the last check, the merge into ${main} would have passed`
        : `The merge into ${main} would pass`;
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
  WOULD_DELETE_DATA: "text-warning",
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

/** The place of the schema change where the merge would stop, such as "5 of 6", or "at position 5" without a total. */
export function getMergeStopPlace({ place }: MergeStop, total: number | null): string {
  return total === null ? `at position ${place}` : `${place} of ${total}`;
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
  return `Pre-merge schema checks for ${here} are already waiting or running, or ${here} is merging.`;
}

/** What the check left after the schema change where the merge would stop, or null when it checked all of them. */
export function getNotCheckedAfterText(notCheckedAfter: number): string | null {
  if (notCheckedAfter === 0) return null;
  return `Infrahub did not check ${pluralize(notCheckedAfter, "later schema revision")}`;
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

export function getMergeCheckNotice(result: BeforeMergeResult | null) {
  switch (getCalculationWarning(result)) {
    case "OUT_OF_DATE":
      return "The pre-merge schema checks are out of date. Check again to refresh the results.";
    case "UNKNOWN":
      return "Infrahub could not confirm whether data changed since the last pre-merge schema checks. Check again to refresh the results.";
    case "DATA_CHANGED":
      return "Data changed since the last pre-merge schema checks. Check again to refresh the results.";
    default:
      return null;
  }
}
