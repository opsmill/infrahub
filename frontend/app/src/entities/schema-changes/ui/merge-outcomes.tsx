import { pluralize } from "@/shared/utils/string";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import {
  countMergeOutcomes,
  type MergeOutcomeCount,
} from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import {
  countMergeMigrations,
  getStepSide,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import {
  EmptyMergeOutcomeBar,
  MergeOutcomeBar,
} from "@/entities/schema-changes/ui/merge-outcome-bar";
import { useOperationTarget } from "@/entities/schema-changes/ui/operation-target";
import { useGetSchemaChangeOperationCounts } from "@/entities/schema-changes/ui/queries/get-schema-change-operation-counts.query";
import { useLoadedSchemaChanges } from "@/entities/schema-changes/ui/schema-change-history";
import { Count } from "@/entities/schema-changes/ui/schema-change-summary-parts";

interface OutcomesProps {
  result: BeforeMergeResult;
  loadingSteps: boolean;
  outcomes: ReturnType<typeof useMergeOutcomes>;
}

export function useMergeOutcomes(
  result: BeforeMergeResult | null,
  branchName: string,
  mainBranchName: string
) {
  const changes = useLoadedSchemaChanges();
  const steps = result?.steps.items ?? [];
  const branch = useGetSchemaChangeOperationCounts({
    branchName,
    schemaChangeIds: steps.flatMap((step) =>
      getStepSide(step) === "BRANCH" && step.schema_change ? [step.schema_change.id] : []
    ),
  });
  const main = useGetSchemaChangeOperationCounts({
    branchName: mainBranchName,
    schemaChangeIds: steps.flatMap((step) =>
      getStepSide(step) === "MAIN" && step.schema_change ? [step.schema_change.id] : []
    ),
  });
  if (!result || branch.isLoading || main.isLoading) return null;
  const countsById = new Map(changes.map((change) => [change.id, change.operation_count]));
  for (const [id, count] of branch.data ?? []) countsById.set(id, count);
  return countMergeOutcomes(result, (step) => {
    const counts = getStepSide(step) === "MAIN" ? main.data : countsById;
    return step.schema_change ? counts?.get(step.schema_change.id) : undefined;
  });
}

export function MergeOutcomes({ result, loadingSteps, outcomes }: OutcomesProps) {
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const { setTarget } = useOperationTarget();
  if (!outcomes) return <EmptyMergeOutcomeBar message="Loading operation counts…" />;
  if (outcomes.total === 0) {
    if (loadingSteps) return <EmptyMergeOutcomeBar message="Loading remaining merge steps…" />;
    if (outcomes.isPartial || outcomes.uncountedStepCount > 0) {
      return <EmptyMergeOutcomeBar message="Could not load all operations for this check." />;
    }
    if (result.out_of_date)
      return (
        <EmptyMergeOutcomeBar message="The last check is out of date. Current merge outcomes have not been calculated." />
      );
    if (result.refusals.length > 0)
      return (
        <EmptyMergeOutcomeBar message="The merge was refused before any operations were counted." />
      );
    return <EmptyMergeOutcomeBar message="The last check found no schema operations to apply." />;
  }

  const select = ({ firstOperation }: MergeOutcomeCount) => {
    if (!firstOperation) return;
    const { step, position } = firstOperation;
    const schemaChangeId = step.schema_change?.id;
    if (!schemaChangeId) return;
    setTarget({ schemaChangeId, position });
    setSelectedId(schemaChangeId);
  };

  return (
    <div className="flex flex-col gap-1.5">
      <MergeTotals
        changes={result.steps.items.length}
        operations={outcomes.total}
        migrations={countMergeMigrations(result.steps.items)}
      />
      <MergeOutcomeBar counts={outcomes.counts} onSelect={select} />
      {outcomes.isPartial && (
        <p className="text-foreground-muted text-xs">
          Counts the operations of the first {result.steps.items.length} of the {result.steps.count}{" "}
          schema changes of the merge.
        </p>
      )}
      {outcomes.uncountedStepCount > 0 && (
        <p className="text-foreground-muted text-xs">
          Leaves out the operations of {pluralize(outcomes.uncountedStepCount, "schema change")}{" "}
          whose operations could not be read.
        </p>
      )}
    </div>
  );
}

export function MergeTotals({
  changes,
  operations,
  migrations,
  partial = false,
  incomplete = false,
}: {
  changes: number;
  operations: number;
  migrations: number;
  partial?: boolean;
  incomplete?: boolean;
}) {
  return (
    <p className="text-foreground-muted text-sm">
      {partial && "At least "}
      <Count count={changes} word="schema change" />
      {" → "}
      {incomplete && !operations ? (
        <span>Operation counts unavailable</span>
      ) : (
        <>
          {incomplete && "at least "}
          <Count count={operations} word="operation" />
        </>
      )}
      {" → "}
      <Count count={migrations} word="migration" />
    </p>
  );
}
