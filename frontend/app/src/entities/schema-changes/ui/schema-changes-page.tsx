import { Button, Card } from "@infrahub/ui";

import { Col, Row } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import UnauthorizedScreen from "@/shared/components/errors/unauthorized-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { TablePagination } from "@/shared/components/table/table-pagination";
import { getTotalPages } from "@/shared/utils/table-pagination";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useSchemaChangesLocation } from "@/entities/schema-changes/ui/hooks/use-schema-changes-location";
import { useGetSchemaChanges } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { SchemaChangeDetails } from "@/entities/schema-changes/ui/schema-change-details";
import { SchemaChangeHistoryList } from "@/entities/schema-changes/ui/schema-change-history-list";

function SchemaChangesHistory({ branchName }: { branchName: string }) {
  const { page, pageSize, offset, setPage, selectedId, setSelectedId, showNewest } =
    useSchemaChangesLocation(branchName);
  const { data, error, isPending, refetch } = useGetSchemaChanges({ limit: pageSize, offset });

  if (isPending) {
    return <LoadingIndicator message="Loading schema changes..." className="grow p-6" />;
  }

  if (error) {
    return (
      <div role="alert" className="flex grow">
        <ErrorScreen
          className="gap-2 text-sm"
          message={
            <Col className="items-center">
              Could not load the schema changes: {error.message}
              <Button variant="outline" size="xs" onPress={() => refetch()}>
                Try again
              </Button>
            </Col>
          }
        />
      </div>
    );
  }

  if (data.count === 0) {
    return (
      <NoDataFound
        title="No schema changes"
        message={`Branch ${branchName} has no schema change yet.`}
      />
    );
  }

  const firstChange = data.items[0];
  if (!firstChange) {
    return (
      <Row role="status" className="px-4 py-4 text-sm">
        Page {page} doesn't exist.
        <Button
          variant="outline"
          size="xs"
          className="ml-auto"
          onPress={() => setPage(getTotalPages(data.count, pageSize))}
        >
          Go to last page
        </Button>
      </Row>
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
      <article className="flex min-w-0 grow flex-col gap-6 px-4 py-6 sm:px-8 lg:overflow-auto">
        <SchemaChangeDetails
          key={schemaChangeId}
          schemaChangeId={schemaChangeId}
          offsetHint={indexOnPage >= 0 ? offset + indexOnPage : offset}
          onShowNewest={showNewest}
          isListed={(id) => data.items.some((change) => change.id === id)}
          onSelect={setSelectedId}
        />
      </article>
    </div>
  );
}

export function SchemaChangesPage() {
  const { isAuthenticated } = useAuth();
  const { currentBranch } = useCurrentBranch();

  return (
    <Card className="flex min-h-0 grow flex-col gap-0 overflow-hidden p-0">
      <header className="flex flex-col gap-1 border-b px-4 py-4 sm:px-6">
        <h1 className="font-semibold text-lg">Schema changes</h1>
        <p className="text-foreground-muted text-sm">
          Every schema change of{" "}
          <span className="break-all font-mono text-xs">{currentBranch.name}</span>, the newest
          first.
        </p>
      </header>
      {isAuthenticated ? (
        <SchemaChangesHistory branchName={currentBranch.name} />
      ) : (
        <UnauthorizedScreen message="Log in to view the schema changes of a branch." defaultOpen />
      )}
    </Card>
  );
}
