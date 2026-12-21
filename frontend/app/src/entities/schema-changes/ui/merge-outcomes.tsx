import { pluralize } from "@/shared/utils/string";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import {
  countMergeOutcomes,
  type MergeOutcomeCount,
} from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import {
  getStepSide,
  isStepChecked,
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
  branchName: string;
  mainBranchName: string;
}

/** The operations of the merge by their outcome on the default branch, each section leading to its first operation. */
export function MergeOutcomes({ loadingSteps, result, branchName, mainBranchName }: OutcomesProps) {
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const { setTarget } = useOperationTarget();
  const changes = useLoadedSchemaChanges();
  const schemaChangeIds = result.steps.items.flatMap(({ schema_change: change }) =>
    change?.branch === branchName ? [change.id] : []
  );
  const operationCounts = useGetSchemaChangeOperationCounts({ branchName, schemaChangeIds });
  // The counts wait for the operation counts, so that the sections do not change size once they arrive.
  if (operationCounts.isPending && schemaChangeIds.length > 0) {
    return <EmptyMergeOutcomeBar message="Loading operation counts…" />;
  }

  const countsById = new Map(changes.map((change) => [change.id, change.operation_count]));
  for (const [id, count] of operationCounts.data ?? []) countsById.set(id, count);
  const outcomes = countMergeOutcomes(result, (step) =>
    step.schema_change ? countsById.get(step.schema_change.id) : undefined
  );
  if (outcomes.total === 0) {
    if (loadingSteps) return <EmptyMergeOutcomeBar message="Loading remaining merge steps…" />;
    if (outcomes.isPartial || outcomes.uncountedStepCount > 0) {
      return (
        <EmptyMergeOutcomeBar message="Could not load all branch operations for this check." />
      );
    }
    if (result.out_of_date)
      return (
        <EmptyMergeOutcomeBar message="The last check is out of date. Current merge outcomes have not been calculated." />
      );
    if (result.refusals.length > 0)
      return (
        <EmptyMergeOutcomeBar message="The merge was refused before any branch operations were counted." />
      );
    return (
      <EmptyMergeOutcomeBar
        message={`The last check found no branch schema operations to apply to ${mainBranchName}.`}
      />
    );
  }

  const select = ({ firstOperation }: MergeOutcomeCount) => {
    if (!firstOperation) return;
    const { step, position } = firstOperation;
    const schemaChangeId = step.schema_change?.id;
    if (!schemaChangeId) return;
    setTarget({ schemaChangeId, position });
    setSelectedId(schemaChangeId);
  };

  const branchSteps = result.steps.items.filter((step) => getStepSide(step) === "BRANCH");
  const migrationCount = branchSteps
    .filter(isStepChecked)
    .reduce((total, step) => total + step.migrations.count, 0);

  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-foreground-muted text-sm">
        <Count count={branchSteps.length} word="schema change" />
        {" → "}
        <Count count={outcomes.total} word="operation" />
        {" → "}
        <Count count={migrationCount} word="migration" />
      </p>
      <MergeOutcomeBar counts={outcomes.counts} mainBranchName={mainBranchName} onSelect={select} />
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
