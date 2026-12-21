import { Button } from "@infrahub/ui";
import type React from "react";

import {
  SchemaChangeImpactStatus,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import {
  MERGE_OUTCOMES,
  type SideOperations,
} from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import {
  countSideStepsByStatus,
  type MergeStepSide,
  type StepStatusCount,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { formatEnumValue, plural } from "@/entities/schema-changes/ui/schema-change.view";

import { MERGE_OUTCOME_FILL, MERGE_OUTCOME_LABEL } from "./result-on-main.view";

const STATUS_DOT: Partial<Record<SchemaChangeStepStatus, string>> = {
  [SchemaChangeStepStatus.PASSES]: "bg-success",
  [SchemaChangeStepStatus.CONFLICT]: "bg-danger",
  [SchemaChangeStepStatus.WOULD_FAIL]: "bg-danger",
};

const UNCHECKED_DOT = "border border-border-strong border-dashed";

/** The words after the number of schema changes with a status; a conflict of the branch is a refusal of the merge. */
function getStatusWords({ status, count }: StepStatusCount, side: MergeStepSide): string {
  switch (status) {
    case SchemaChangeStepStatus.PASSES:
      return count === 1 ? "passes" : "pass";
    case SchemaChangeStepStatus.CONFLICT:
      return side === "BRANCH" ? "refused" : plural(count, "conflict");
    case SchemaChangeStepStatus.SKIPPED:
      return "left out";
    default:
      return formatEnumValue(status).toLowerCase();
  }
}

function StepCounts({
  counts,
  side,
  label,
}: {
  counts: StepStatusCount[];
  side: MergeStepSide;
  label: string;
}) {
  return (
    <ul aria-label={label} className="flex flex-wrap gap-x-3 gap-y-1 text-sm">
      {counts.map((count) => (
        <li key={count.status} className="inline-flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className={classNames("size-2 rounded-full", STATUS_DOT[count.status] ?? UNCHECKED_DOT)}
          />
          <span>
            <span className="font-semibold tabular-nums">{formatNumberDisplay(count.count)}</span>{" "}
            {getStatusWords(count, side)}
          </span>
        </li>
      ))}
    </ul>
  );
}

function OperationCounts({
  operations,
  title,
  partial,
}: {
  operations: SideOperations;
  title: string;
  partial: boolean;
}) {
  const incomplete = partial || operations.uncountedStepCount > 0;
  if (incomplete && !operations.total)
    return <p className="text-foreground-muted text-sm">Operation counts unavailable</p>;
  return (
    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
      <span className="text-foreground-muted tabular-nums">
        {incomplete && "At least "}
        {formatNumberDisplay(operations.total)} {plural(operations.total, "operation")}
      </span>
      <ul aria-label={`${title}, operations by impact`} className="flex flex-wrap gap-x-3 gap-y-1">
        {MERGE_OUTCOMES.map((outcome) => {
          const count = operations.counts[outcome];
          if (!count) return null;
          return (
            <li key={outcome} className="inline-flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className={classNames("size-2 shrink-0 rounded-full", MERGE_OUTCOME_FILL[outcome])}
              />
              <span>
                <span className="font-semibold tabular-nums">{formatNumberDisplay(count)}</span>{" "}
                {MERGE_OUTCOME_LABEL[outcome]}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

interface MergeStepProps {
  source: string;
  operations?: SideOperations;
  where: string;
  side: MergeStepSide;
  result?: BeforeMergeResult | null;
  checkStateLabel?: string;
  loadingSteps?: boolean;
  action?: React.ReactNode;
}

function MergeStep({
  source,
  operations,
  where,
  side,
  result,
  checkStateLabel,
  loadingSteps,
  action,
}: MergeStepProps) {
  const title = `From ${source}`;
  const summary =
    result?.status === SchemaChangeImpactStatus.DONE ? countSideStepsByStatus(result, side) : null;
  const countLabel = () => {
    if (checkStateLabel) return checkStateLabel;
    if (!result) return "Not checked yet";
    if (result.status === SchemaChangeImpactStatus.FAILED) return "Check failed";
    if (!summary) return "Awaiting check result";
    if (result.steps.items.length < result.steps.count) {
      return summary.total
        ? `At least ${formatNumberDisplay(summary.total)} ${plural(summary.total, "schema change")}`
        : loadingSteps
          ? "Loading remaining steps…"
          : "Some steps could not be loaded";
    }
    if (!summary.total) {
      return result.refusals.length
        ? "Merge refused before this step was counted"
        : `No schema changes from ${source}`;
    }
    return `${formatNumberDisplay(summary.total)} ${plural(summary.total, "schema change")}`;
  };
  const isMain = side === "MAIN";
  return (
    <li
      className={classNames(
        "relative flex min-w-0 flex-col gap-1.5 rounded-md px-3 py-2.5",
        isMain ? "bg-info-surface/40" : "bg-content-muted"
      )}
    >
      {!isMain && (
        <Icon
          icon="mdi:arrow-right"
          aria-hidden="true"
          className="pointer-events-none absolute top-1/2 -left-7 hidden size-5 -translate-y-1/2 text-foreground-muted md:block"
        />
      )}
      <div className="wrap-anywhere flex flex-wrap items-center gap-x-2 text-sm">
        <span className="font-medium">{title}</span>
        <span className="text-foreground-muted">· {where}</span>
      </div>
      <div className="flex min-h-7 flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <span className="wrap-anywhere text-foreground-muted tabular-nums">{countLabel()}</span>
        {summary && summary.total > 0 && (
          <StepCounts counts={summary.counts} side={side} label={`${title}, by status`} />
        )}
        {action}
      </div>
      {summary && summary.total > 0 && operations && result && (
        <OperationCounts
          operations={operations}
          title={title}
          partial={result.steps.items.length < result.steps.count}
        />
      )}
    </li>
  );
}

interface MergeStepsProps {
  operations?: Record<MergeStepSide, SideOperations>;
  result?: BeforeMergeResult | null;
  checkStateLabel?: string;
  loadingSteps?: boolean;
  mainBranchName: string;
  /** "this branch", or "the branch" where the view belongs to a proposed change. */
  here: string;
  /** Selects the first schema change of the default branch in the history; absent when none can be selected. */
  onViewMainChanges?: () => void;
}

/**
 * The merge in its two steps, side by side: the schema changes of the default branch run first on
 * the objects of the branch, then the schema changes of the branch run on the objects of the
 * default branch. Each step counts its schema changes by status.
 */
export function MergeSteps({
  operations,
  result,
  checkStateLabel,
  loadingSteps,
  mainBranchName,
  here,
  onViewMainChanges,
}: MergeStepsProps) {
  return (
    <ol
      aria-label="The merge runs in two steps"
      className="grid grid-cols-1 gap-2 md:grid-cols-2 md:gap-8"
    >
      <MergeStep
        source={mainBranchName}
        where={`On ${here}'s objects`}
        operations={operations?.MAIN}
        side="MAIN"
        checkStateLabel={checkStateLabel}
        loadingSteps={loadingSteps}
        result={result}
        action={
          onViewMainChanges && (
            <Button
              variant="ghost"
              size="xs"
              className="-mr-1.5 ml-auto"
              onPress={onViewMainChanges}
            >
              View in the history
              <Icon icon="mdi:arrow-right" aria-hidden="true" />
            </Button>
          )
        }
      />
      <MergeStep
        source={here}
        where={`On ${mainBranchName}'s objects`}
        operations={operations?.BRANCH}
        side="BRANCH"
        checkStateLabel={checkStateLabel}
        loadingSteps={loadingSteps}
        result={result}
      />
    </ol>
  );
}
