import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";
import { useGetSchemaChangeToMergeCount } from "@/entities/schema-changes/ui/queries/get-schema-changes-to-merge.query";

export interface SchemaMigrationsTabProps {
  sourceBranch: string;
  proposedChangeId: string;
}

function SchemaMigrationsTabWithCount({
  sourceBranch,
  proposedChangeId,
}: SchemaMigrationsTabProps) {
  const { isPending, data: count } = useGetSchemaChangeToMergeCount({ branchName: sourceBranch });

  return (
    <ProposedChangeTab
      to={getProposedChangeDetailsUrl(proposedChangeId, "schema-migrations")}
      label="Schema migrations"
      count={count}
      isCountLoading={isPending}
    />
  );
}

export function SchemaMigrationsTab(props: SchemaMigrationsTabProps) {
  const { isAuthenticated } = useAuth();

  // Only an authenticated user can read the schema changes, so the tab counts them for no one else.
  if (!isAuthenticated) {
    return (
      <ProposedChangeTab
        to={getProposedChangeDetailsUrl(props.proposedChangeId, "schema-migrations")}
        label="Schema migrations"
      />
    );
  }
  return <SchemaMigrationsTabWithCount {...props} />;
}
