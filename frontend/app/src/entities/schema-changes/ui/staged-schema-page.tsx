import { useQuery, useQueryClient } from "@tanstack/react-query";
import React from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { LoadFailedScreen } from "@/shared/components/errors/load-failed-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import UnauthorizedScreen from "@/shared/components/errors/unauthorized-screen";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { Link } from "@/shared/components/ui/link";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { useRefreshOnProgress } from "@/entities/schema-changes/ui/hooks/use-refresh-on-progress";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { getStagedSchemaChangeQueryOptions } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SchemaChangeContent } from "@/entities/schema-changes/ui/schema-change-details";
import {
  SchemaChangesBranchProvider,
  useSchemaChangesBranchName,
} from "@/entities/schema-changes/ui/schema-changes-branch";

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
    return <LoadingIndicator message="Refreshing the staged schema..." />;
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
    return <LoadingIndicator message="Loading the staged schema..." />;
  }
  if (detail.data?.status !== SchemaChangeStatus.STAGED) {
    return (
      <NoDataFound
        icon={<Icon icon="mdi:file-document-edit-outline" className="mb-2 text-3xl" />}
        title="No staged schema"
        message={
          <p className="max-w-prose text-pretty text-center">
            Staging lets you review schema changes and see which objects they would affect before
            applying them to this branch.{" "}
            <Link
              to="https://docs.infrahub.app/schema/stage-a-schema-change"
              target="_blank"
              rel="noopener noreferrer"
            >
              How to stage a schema change
            </Link>
          </p>
        }
      />
    );
  }
  return (
    <SchemaChangeContent key={detail.data.id} change={detail.data} stagedState={stagedState} />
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
        title="Staged schema"
        description={
          <>
            Review the changes staged for{" "}
            <span className="font-mono text-foreground text-xs">{branchName}</span> before applying
            them.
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
          <UnauthorizedScreen message="Log in to view the staged schema of a branch." defaultOpen />
        )}
      </article>
    </Content.Card>
  );
}
