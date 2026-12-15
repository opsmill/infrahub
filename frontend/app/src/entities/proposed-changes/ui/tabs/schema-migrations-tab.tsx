import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";
import { useGetSchemaChangeCount } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";

export interface SchemaChangesTabProps {
  sourceBranch: string;
  proposedChangeId: string;
}

function SchemaChangesTabWithCount({ sourceBranch, proposedChangeId }: SchemaChangesTabProps) {
  // The tab leaves out the staged schema change, so its count does too.
  const { isPending, data: count } = useGetSchemaChangeCount({
    branchName: sourceBranch,
    includeStaged: false,
  });

  return (
    <ProposedChangeTab
      to={getProposedChangeDetailsUrl(proposedChangeId, "schema-migrations")}
      label="Schema migrations"
      count={count}
      isCountLoading={isPending}
    />
  );
}

export function SchemaMigrationsTab(props: SchemaChangesTabProps) {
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
  return <SchemaChangesTabWithCount {...props} />;
}
