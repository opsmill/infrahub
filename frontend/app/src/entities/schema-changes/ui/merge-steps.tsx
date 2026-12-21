import { Button } from "@infrahub/ui";
import type React from "react";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import {
  MERGE_OUTCOMES,
  type SideOperations,
} from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import {
  countMergeMigrations,
  getStepSide,
  type MergeStepSide,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { plural } from "@/entities/schema-changes/ui/schema-change.view";

import { MergeTotals } from "./merge-outcomes";
import { MERGE_OUTCOME_FILL, MERGE_OUTCOME_LABEL } from "./result-on-main.view";

function OperationCounts({ operations, title }: { operations: SideOperations; title: string }) {
  return (
    <ul
      aria-label={`${title}, operations by impact`}
      className="flex flex-wrap gap-x-2 gap-y-1 text-xs"
    >
      {MERGE_OUTCOMES.map((outcome) => {
        const count = operations.counts[outcome];
        if (!count) return null;
        return (
          <li key={outcome} className="inline-flex items-center gap-1">
            <span
              aria-hidden="true"
              className={classNames("size-1.5 shrink-0 rounded-full", MERGE_OUTCOME_FILL[outcome])}
            />
            <span>
              <span className="font-semibold tabular-nums">{formatNumberDisplay(count)}</span>{" "}
              {MERGE_OUTCOME_LABEL[outcome]}
            </span>
          </li>
        );
      })}
    </ul>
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
  const steps =
    result?.status === SchemaChangeImpactStatus.DONE
      ? result.steps.items.filter((step) => getStepSide(step) === side)
      : null;
  const countLabel = () => {
    if (checkStateLabel) return checkStateLabel;
    if (!result) return "Not checked yet";
    if (result.status === SchemaChangeImpactStatus.FAILED) return "Check failed";
    if (!steps) return "Awaiting check result";
    if (result.steps.items.length < result.steps.count) {
      return steps.length
        ? `At least ${formatNumberDisplay(steps.length)} ${plural(steps.length, "schema change")}`
        : loadingSteps
          ? "Loading remaining steps…"
          : "Some steps could not be loaded";
    }
    if (!steps.length) {
      return result.refusals.length
        ? "Merge refused before this step was counted"
        : `No schema changes from ${source}`;
    }
    return `${formatNumberDisplay(steps.length)} ${plural(steps.length, "schema change")}`;
  };
  const isMain = side === "MAIN";
  return (
    <li
      className={classNames(
        "relative flex min-w-0 flex-col gap-1 rounded-md px-3 py-2",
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
        {action}
      </div>
      {steps && steps.length > 0 && operations && result ? (
        <>
          <MergeTotals
            changes={steps.length}
            operations={operations.total}
            migrations={countMergeMigrations(steps)}
            partial={result.steps.items.length < result.steps.count}
            incomplete={operations.uncountedStepCount > 0}
          />
          {operations.total > 0 && <OperationCounts operations={operations} title={title} />}
        </>
      ) : (
        <p className="wrap-anywhere text-foreground-muted text-sm tabular-nums">{countLabel()}</p>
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
 * default branch.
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
              className="-my-1 -mr-1.5 ml-auto"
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
