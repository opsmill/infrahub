import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import { countMergeOutcomes } from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import {
  countMergeMigrations,
  getStepSide,
  type MergeStepSide,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { useGetSchemaChangeOperationCounts } from "@/entities/schema-changes/ui/queries/get-schema-change-operation-counts.query";
import { plural } from "@/entities/schema-changes/ui/schema-change.view";
import { useLoadedSchemaChanges } from "@/entities/schema-changes/ui/schema-change-history";

import { MergeTotals, OperationCounts } from "./merge-outcomes";
import { SchemaChangeLoadFailed } from "./schema-change-load-failed";

interface MergeStepProps {
  source: string;
  branchName: string;
  where: string;
  side: MergeStepSide;
  result?: BeforeMergeResult | null;
  checkStateLabel?: string;
  loadingSteps?: boolean;
}

function MergeStep({
  source,
  branchName,
  where,
  side,
  result,
  checkStateLabel,
  loadingSteps,
}: MergeStepProps) {
  const title = `${side === "MAIN" ? "Changes" : "Merge"} from ${source}`;
  const steps =
    result?.status === SchemaChangeImpactStatus.DONE
      ? result.steps.items.filter((step) => getStepSide(step) === side)
      : null;
  const changes = useLoadedSchemaChanges();
  const { data, isLoading, error, refetch } = useGetSchemaChangeOperationCounts({
    branchName,
    schemaChangeIds:
      steps?.flatMap((step) => (step.schema_change ? [step.schema_change.id] : [])) ?? [],
  });
  const counts = new Map(data);
  if (side === "BRANCH") {
    for (const change of changes)
      if (!counts.has(change.id)) counts.set(change.id, change.operation_count);
  }
  const operations =
    steps && !isLoading
      ? countMergeOutcomes(steps, (step) =>
          step.schema_change ? counts.get(step.schema_change.id) : undefined
        )
      : null;
  const countLabel = () => {
    if (checkStateLabel) return checkStateLabel;
    if (!result) return "Not checked yet";
    if (result.status === SchemaChangeImpactStatus.FAILED) return "The checks could not finish";
    if (!steps) return "Waiting for pre-merge schema checks";
    if (result.steps.items.length < result.steps.count) {
      return steps.length
        ? `At least ${formatNumberDisplay(steps.length)} ${plural(steps.length, "schema revision")}`
        : loadingSteps
          ? "Loading remaining schema revisions…"
          : "Some schema revisions could not be loaded";
    }
    if (!steps.length) {
      return result.refusals.length
        ? "The merge is blocked. No schema revisions are listed."
        : `No schema revisions from ${source}`;
    }
    return `${formatNumberDisplay(steps.length)} ${plural(steps.length, "schema revision")}`;
  };
  const isMain = side === "MAIN";
  return (
    <li
      className={classNames(
        "relative flex min-w-0 flex-col gap-1 rounded-lg px-3 py-2.5",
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
      <div className="flex flex-wrap items-center gap-x-2 text-sm wrap-anywhere">
        <span className="font-semibold">{title}</span>
        {isMain && (
          <Explanation label={`About changes from ${source}`}>
            The merge first applies schema revisions from {source} to objects created or changed on
            the branch. A rebase brings changes from {source} into the branch before merging.
          </Explanation>
        )}
      </div>
      <p className="text-xs wrap-anywhere text-foreground-muted">{where}</p>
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
        <p className="text-sm wrap-anywhere text-foreground-muted tabular-nums">{countLabel()}</p>
      )}
      {error && (
        <SchemaChangeLoadFailed
          message={`Could not load operation counts from ${source}: ${error.message}`}
          onRetry={refetch}
        />
      )}
    </li>
  );
}

interface MergeStepsProps {
  branchName: string;
  result?: BeforeMergeResult | null;
  checkStateLabel?: string;
  loadingSteps?: boolean;
  mainBranchName: string;
  /** "this branch", or "the branch" where the view belongs to a proposed change. */
  here: string;
}

/**
 * The merge in its two steps, side by side: the schema changes of the default branch run first on
 * the objects of the branch, then the schema changes of the branch run on the objects of the
 * default branch.
 */
export function MergeSteps({
  branchName,
  result,
  checkStateLabel,
  loadingSteps,
  mainBranchName,
  here,
}: MergeStepsProps) {
  return (
    <ol
      aria-label="The merge runs in two steps"
      className="grid grid-cols-1 gap-2 md:grid-cols-2 md:gap-8"
    >
      <MergeStep
        source={mainBranchName}
        where={`Effect on ${here}’s objects`}
        branchName={mainBranchName}
        side="MAIN"
        checkStateLabel={checkStateLabel}
        loadingSteps={loadingSteps}
        result={result}
      />
      <MergeStep
        source={here}
        where={`Effect on ${mainBranchName}’s objects`}
        branchName={branchName}
        side="BRANCH"
        checkStateLabel={checkStateLabel}
        loadingSteps={loadingSteps}
        result={result}
      />
    </ol>
  );
}
