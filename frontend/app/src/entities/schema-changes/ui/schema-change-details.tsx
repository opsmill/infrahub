import { Button } from "@infrahub/ui";
import { useQueryClient } from "@tanstack/react-query";
import React from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { getRevisionOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import {
  getSchemaChangeFailures,
  getStagedStateOf,
  isStagedStateRunning,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { useResultOnMain } from "@/entities/schema-changes/ui/result-on-main";
import { useSchemaChangeHistory } from "@/entities/schema-changes/ui/schema-change-history";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SchemaChangeOperations } from "@/entities/schema-changes/ui/schema-change-operations";
import { SchemaChangeSteps } from "@/entities/schema-changes/ui/schema-change-steps";
import {
  SchemaChangeSummary,
  SchemaChangeSummaryFrame,
} from "@/entities/schema-changes/ui/schema-change-summary";
import { StagedImpactValidations } from "@/entities/schema-changes/ui/staged-impact-validations";

interface SchemaChangeDetailsProps {
  schemaChangeId: string;
  onShowNewest: () => void;
  /** Whether the title takes the focus once the schema change shows, as after a move to it. */
  isTitleFocused: boolean;
  /** The control that moves to the newer or the older schema change, which every state shows. */
  navigation: React.ReactNode;
}

/** Reads every schema change query again once a load, apply or impact calculation finishes. */
function useRefreshWhenWorkSettles(isRunning: boolean) {
  const queryClient = useQueryClient();
  const wasRunning = React.useRef(false);

  React.useEffect(() => {
    if (wasRunning.current && !isRunning) {
      queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.all });
    }
    wasRunning.current = isRunning;
  }, [isRunning, queryClient]);
}

export function SchemaChangeDetails({
  schemaChangeId,
  onShowNewest,
  isTitleFocused,
  navigation,
}: SchemaChangeDetailsProps) {
  const { data: change, error, isPending, refetch } = useGetSchemaChange({ schemaChangeId });
  const stagedState = getStagedStateOf(change);
  const resultOnMain = useResultOnMain();
  const { scope } = useSchemaChangeHistory();
  useRefreshWhenWorkSettles(
    change?.status === SchemaChangeStatus.RUNNING ||
      (stagedState !== null && isStagedStateRunning(stagedState))
  );

  if (isPending) {
    return (
      <SchemaChangeSummaryFrame
        navigation={navigation}
        header={
          <LoadingIndicator message="Loading the schema change..." className="justify-start" />
        }
      />
    );
  }

  if (error instanceof SchemaChangeNotFoundError) {
    return (
      <SchemaChangeSummaryFrame
        navigation={navigation}
        header={<span className="text-sm">This branch has no schema change with this ID.</span>}
        meta={
          <Button variant="outline" size="xs" className="self-start" onPress={onShowNewest}>
            View the newest schema change
          </Button>
        }
      />
    );
  }

  if (error) {
    return (
      <SchemaChangeSummaryFrame
        navigation={navigation}
        meta={
          <SchemaChangeLoadFailed
            message={`Could not load the schema change: ${error.message}`}
            onRetry={refetch}
          />
        }
      />
    );
  }

  // A merge never applies the staged schema change, so a history of the merge leaves it out.
  if (scope === "MERGE" && change.status !== SchemaChangeStatus.APPLIED) {
    return (
      <SchemaChangeSummaryFrame
        navigation={navigation}
        header={
          <span className="text-sm">
            {change.status === SchemaChangeStatus.STAGED
              ? "This is the staged schema of the branch. It applies to the branch only, so this list leaves it out."
              : `This schema load ${change.status === SchemaChangeStatus.RUNNING ? "is still running" : "failed"}. Only applied revisions are eligible to merge.`}
          </span>
        }
        meta={
          <Button variant="outline" size="xs" className="self-start" onPress={onShowNewest}>
            View the newest schema change
          </Button>
        }
      />
    );
  }

  const failures = getSchemaChangeFailures(change);
  const onMainStep = resultOnMain ? getRevisionOnMain(resultOnMain.result, change)?.step : null;

  return (
    <div className="flex flex-col gap-8">
      <SchemaChangeSummary
        change={change}
        stagedState={stagedState}
        failures={failures}
        isTitleFocused={isTitleFocused}
        navigation={navigation}
        onDiscarded={onShowNewest}
      />
      <SchemaChangeOperations
        schemaChangeId={change.id}
        status={change.status}
        failures={failures}
        impact={change.impact}
        onMainLocation={
          resultOnMain?.result && onMainStep
            ? {
                branchName: change.branch,
                targetLabel: resultOnMain.mainBranchName,
                resultId: resultOnMain.result.id,
                step: onMainStep,
              }
            : null
        }
      />
      {change.impact && (
        <StagedImpactValidations impact={change.impact} branchName={change.branch} />
      )}
      <SchemaChangeSteps schemaChangeId={change.id} steps={change.steps} />
    </div>
  );
}
