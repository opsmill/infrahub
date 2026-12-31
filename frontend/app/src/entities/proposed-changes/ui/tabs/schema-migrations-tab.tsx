import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";
import { useGetSchemaChangeToMergeCount } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";

export interface SchemaMigrationsTabProps {
  sourceBranch: string;
  proposedChangeId: string;
}

function SchemaMigrationsTabWithCount({
  sourceBranch,
  proposedChangeId,
}: SchemaMigrationsTabProps) {
  const proposedChangeUrls = useProposedChangeUrls();

  const { isPending, data: count } = useGetSchemaChangeToMergeCount({ branchName: sourceBranch });

  return (
    <ProposedChangeTab
      to={proposedChangeUrls.details(proposedChangeId, "schema-migrations")}
      label="Schema Migrations"
      count={count}
      isCountLoading={isPending}
    />
  );
}

export function SchemaMigrationsTab(props: SchemaMigrationsTabProps) {
  const proposedChangeUrls = useProposedChangeUrls();

  const { isAuthenticated } = useAuth();

  // Only an authenticated user can read the schema changes, so the tab counts them for no one else.
  if (!isAuthenticated) {
    return (
      <ProposedChangeTab
        to={proposedChangeUrls.details(props.proposedChangeId, "schema-migrations")}
        label="Schema Migrations"
      />
    );
  }
  return <SchemaMigrationsTabWithCount {...props} />;
}
