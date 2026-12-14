import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import UnauthorizedScreen from "@/shared/components/errors/unauthorized-screen";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { TablePagination } from "@/shared/components/table/table-pagination";
import { useTablePagination } from "@/shared/hooks/use-table-pagination";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import { useGetSchemaChanges } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { SCHEMA_CHANGES_PAGINATION_PREFIX } from "@/entities/schema-changes/ui/routing/schema-changes-urls";
import { SchemaChangeDetails } from "@/entities/schema-changes/ui/schema-change-details";
import { SchemaChangeHistoryList } from "@/entities/schema-changes/ui/schema-change-history-list";

function SchemaChangesHistory({ branchName }: { branchName: string }) {
  const { page, pageSize, offset, setPage } = useTablePagination({
    urlPrefix: SCHEMA_CHANGES_PAGINATION_PREFIX,
  });
  const [selectedId, setSelectedId] = useSelectedSchemaChangeId();
  const { data, error, isPending } = useGetSchemaChanges({ limit: pageSize, offset });

  if (isPending) {
    return <LoadingIndicator message="Loading schema changes..." className="grow p-6" />;
  }

  if (error) {
    return <ErrorScreen message={`Could not load the schema changes: ${error.message}`} />;
  }

  const firstChange = data.items[0];
  if (!firstChange) {
    return (
      <NoDataFound
        title="No schema changes"
        message={`Branch ${branchName} has no schema change yet.`}
      />
    );
  }

  const schemaChangeId = selectedId ?? firstChange.id;
  const indexOnPage = data.items.findIndex((change) => change.id === schemaChangeId);

  return (
    <div className="min-h-0 grow overflow-auto lg:flex lg:overflow-hidden">
      <aside
        aria-label={`Schema changes of ${branchName}`}
        className="flex flex-col border-b lg:w-80 lg:shrink-0 lg:overflow-auto lg:border-r lg:border-b-0"
      >
        <SchemaChangeHistoryList
          changes={data.items}
          selectedId={schemaChangeId}
          onSelect={setSelectedId}
        />
        {data.count > pageSize && (
          <TablePagination
            aria-label="Pages of schema changes"
            page={page}
            pageSize={pageSize}
            totalCount={data.count}
            onPageChange={setPage}
            className="mt-auto border-t"
          />
        )}
      </aside>
      <article className="flex min-w-0 grow flex-col px-4 py-6 sm:px-8 lg:overflow-auto">
        <SchemaChangeDetails
          key={schemaChangeId}
          schemaChangeId={schemaChangeId}
          offsetHint={indexOnPage >= 0 ? offset + indexOnPage : offset}
        />
      </article>
    </div>
  );
}

export function SchemaChangesPage() {
  const { isAuthenticated } = useAuth();
  const { currentBranch } = useCurrentBranch();

  return (
    <Content.Card className="flex grow flex-col overflow-hidden">
      <Content.CardTitle
        title="Schema changes"
        description={`Every change to the schema of branch ${currentBranch.name}, the newest first`}
      />
      {isAuthenticated ? (
        <SchemaChangesHistory branchName={currentBranch.name} />
      ) : (
        <UnauthorizedScreen message="Log in to view the schema changes of a branch." defaultOpen />
      )}
    </Content.Card>
  );
}
