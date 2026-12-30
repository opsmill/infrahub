import { useQuery, useQueryClient } from "@tanstack/react-query";
import React from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { LoadFailedScreen } from "@/shared/components/errors/load-failed-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import UnauthorizedScreen from "@/shared/components/errors/unauthorized-screen";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { useRefreshOnProgress } from "@/entities/schema-changes/ui/hooks/use-refresh-on-progress";
import { OperationTargetProvider } from "@/entities/schema-changes/ui/operation-target";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { getStagedSchemaChangeQueryOptions } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SchemaChangeContent } from "@/entities/schema-changes/ui/schema-change-details";
import {
  SchemaChangesBranchProvider,
  useSchemaChangesBranchName,
} from "@/entities/schema-changes/ui/schema-changes-branch";

import { getStatusLook } from "./schema-change.view";

function StagedSchema() {
  const branchName = useSchemaChangesBranchName();
  // The detail already polls while a calculation or apply runs.
  const staged = useQuery({
    ...getStagedSchemaChangeQueryOptions({ branchName }),
    refetchInterval: false,
  });
  const detail = useGetSchemaChange(
    { schemaChangeId: staged.data?.id ?? "" },
    { enabled: !!staged.data }
  );
  const stagedState = useRefreshOnProgress(detail.data);

  const missing = detail.error instanceof SchemaChangeNotFoundError;
  const staleId =
    missing || (detail.data && detail.data.status !== SchemaChangeStatus.STAGED)
      ? staged.data?.id
      : undefined;
  const refreshStaged = staged.refetch;
  React.useEffect(() => {
    if (staleId) refreshStaged({ cancelRefetch: false });
  }, [staleId, refreshStaged]);

  if (staleId && staged.isFetching)
    return <LoadingIndicator message="Refreshing the staged schema…" />;
  const error = staged.error ?? detail.error;
  if (error) {
    return (
      <LoadFailedScreen
        message={`Could not load the staged schema: ${error.message}`}
        action={{
          label: "Try again",
          onPress: () => (staged.error || missing ? staged.refetch() : detail.refetch()),
        }}
      />
    );
  }
  if (staged.isPending || (staged.data && detail.isPending)) {
    return <LoadingIndicator message="Loading the staged schema…" />;
  }
  if (detail.data?.status !== SchemaChangeStatus.STAGED) {
    return (
      <NoDataFound
        icon={<Icon icon={getStatusLook("STAGED").icon} className="mb-2 text-3xl" />}
        title="No staged schema"
        message={
          <p className="max-w-prose text-center text-pretty">
            To preview the migrations and validation results, run{" "}
            <code className="wrap-anywhere">
              infrahubctl schema load --stage --branch BRANCH FILE
            </code>
            . Replace BRANCH with <strong className="wrap-anywhere">{branchName}</strong> and FILE
            with the path to your schema file.
          </p>
        }
      />
    );
  }
  return (
    <OperationTargetProvider key={detail.data.id}>
      <SchemaChangeContent change={detail.data} stagedState={stagedState} />
    </OperationTargetProvider>
  );
}

export function StagedSchemaPage() {
  const { currentBranch } = useCurrentBranch();
  const { isAuthenticated } = useAuth();
  const queryClient = useQueryClient();
  const branchName = currentBranch.name;

  return (
    <Content.Card className="flex min-h-0 grow flex-col overflow-hidden">
      <Content.CardTitle
        title="Staged Schema"
        description={
          <>
            Review the impact of the staged schema on{" "}
            <span className="font-mono text-xs text-foreground">{branchName}</span> before applying
            it.
          </>
        }
        reload={
          isAuthenticated
            ? () =>
                queryClient.invalidateQueries({
                  queryKey: schemaChangesQueryKeys.branch(branchName),
                })
            : undefined
        }
      />
      <article className="relative min-h-0 grow overflow-y-auto bg-content p-4 sm:p-6">
        {isAuthenticated ? (
          <SchemaChangesBranchProvider key={branchName} branchName={branchName}>
            <StagedSchema />
          </SchemaChangesBranchProvider>
        ) : (
          <UnauthorizedScreen message="Sign in to view this branch’s staged schema." defaultOpen />
        )}
      </article>
    </Content.Card>
  );
}
