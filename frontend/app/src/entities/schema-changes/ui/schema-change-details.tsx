import { Button } from "@infrahub/ui";
import type React from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { Link } from "@/shared/components/ui/link";

import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import type { StagedState } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { getRevisionOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getCalculationWarning } from "@/entities/schema-changes/domain/rules/impact-calculation";
import { getSchemaChangeFailures } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useRefreshOnProgress } from "@/entities/schema-changes/ui/hooks/use-refresh-on-progress";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { type ResultOnMain, useResultOnMain } from "@/entities/schema-changes/ui/result-on-main";
import { useSchemaMigrationUrls } from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import { useSchemaChangeHistory } from "@/entities/schema-changes/ui/schema-change-history";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SchemaChangeOperations } from "@/entities/schema-changes/ui/schema-change-operations";
import { SchemaChangeSteps } from "@/entities/schema-changes/ui/schema-change-steps";
import {
  SchemaChangeSummary,
  SchemaChangeSummaryFrame,
} from "@/entities/schema-changes/ui/schema-change-summary";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";
import { StagedImpactValidations } from "@/entities/schema-changes/ui/staged-impact-validations";

interface SchemaChangeDetailsProps {
  schemaChangeId: string;
  onShowNewest: () => void;
  newestIsAttempt: boolean;
  titleRef?: React.Ref<HTMLHeadingElement>;
  /** The control that moves to the newer or the older schema change, which every state shows. */
  navigation: React.ReactNode;
}

export function SchemaChangeDetails({
  schemaChangeId,
  onShowNewest,
  newestIsAttempt,
  titleRef,
  navigation,
}: SchemaChangeDetailsProps) {
  const schemaMigrationUrls = useSchemaMigrationUrls();

  const { data: change, error, isPending, refetch } = useGetSchemaChange({ schemaChangeId });
  const resultOnMain = useResultOnMain();
  const { scope } = useSchemaChangeHistory();
  const branchParam = useBranchQueryParam(useSchemaChangesBranchName());
  useRefreshOnProgress(change);

  if (isPending) {
    return (
      <SchemaChangeSummaryFrame
        navigation={navigation}
        header={<LoadingIndicator message="Loading the schema change…" className="justify-start" />}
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
            {newestIsAttempt ? "View the latest load attempt" : "View the newest schema revision"}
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

  if (
    change.status === SchemaChangeStatus.STAGED ||
    (scope === "MERGE" && change.status !== SchemaChangeStatus.APPLIED)
  ) {
    return (
      <SchemaChangeSummaryFrame
        navigation={navigation}
        header={
          <span className="text-sm">
            {change.status === SchemaChangeStatus.STAGED ? (
              <>
                This change is still staged. It will appear in the history once applied.{" "}
                <Link to={schemaMigrationUrls.staged(branchParam)}>Review the staged schema</Link>
              </>
            ) : (
              `${change.status === SchemaChangeStatus.RUNNING ? "The schema files are still loading." : "The schema files failed to load."} Only applied schema revisions are eligible to merge.`
            )}
          </span>
        }
        meta={
          <Button variant="outline" size="xs" className="self-start" onPress={onShowNewest}>
            {newestIsAttempt ? "View the latest load attempt" : "View the newest schema revision"}
          </Button>
        }
      />
    );
  }

  return (
    <SchemaChangeContent
      change={change}
      titleRef={titleRef}
      navigation={navigation}
      resultOnMain={resultOnMain}
    />
  );
}

interface SchemaChangeContentProps {
  stagedState?: StagedState | null;
  change: SchemaChangeDetail;
  titleRef?: React.Ref<HTMLHeadingElement>;
  navigation?: React.ReactNode;
  resultOnMain?: ResultOnMain | null;
}

export function SchemaChangeContent({
  stagedState = null,
  change,
  titleRef,
  navigation,
  resultOnMain,
}: SchemaChangeContentProps) {
  const failures = getSchemaChangeFailures(change);
  const onMainStep = resultOnMain ? getRevisionOnMain(resultOnMain.result, change)?.step : null;

  return (
    <div className="flex flex-col gap-8">
      <SchemaChangeSummary
        change={change}
        stagedState={stagedState}
        failures={failures}
        titleRef={titleRef}
        navigation={navigation}
      />
      <SchemaChangeOperations
        schemaChangeId={change.id}
        status={change.status}
        failures={failures}
        impact={stagedState === "APPLYING" ? null : change.impact}
        onMainLocation={
          resultOnMain?.result && onMainStep
            ? {
                branchName: change.branch,
                targetLabel: resultOnMain.mainBranchName,
                mainBranchName: resultOnMain.mainBranchName,
                historical: !!getCalculationWarning(resultOnMain.result),
                resultId: resultOnMain.result.id,
                step: onMainStep,
              }
            : null
        }
      />
      {change.impact && (
        <StagedImpactValidations impact={change.impact} branchName={change.branch} />
      )}
      {(!stagedState || change.steps.count > 0) && (
        <SchemaChangeSteps schemaChangeId={change.id} steps={change.steps} />
      )}
    </div>
  );
}
