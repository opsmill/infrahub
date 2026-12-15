import { Button, Card, Spinner } from "@infrahub/ui";
import { useEffect, useState } from "react";

import { Col } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import UnauthorizedScreen from "@/shared/components/errors/unauthorized-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getLoadedSchemaChanges } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { useSchemaChangesLocation } from "@/entities/schema-changes/ui/hooks/use-schema-changes-location";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { useGetSchemaChanges } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { SchemaChangeDetails } from "@/entities/schema-changes/ui/schema-change-details";
import { SchemaChangeHistoryList } from "@/entities/schema-changes/ui/schema-change-history-list";
import { SchemaChangePager } from "@/entities/schema-changes/ui/schema-change-pager";

function SchemaChangesHistory({ branchName }: { branchName: string }) {
  const { selectedId, setSelectedId, showNewest } = useSchemaChangesLocation(branchName);
  // The schema change whose title takes the focus once it shows, after a move with the pager.
  const [movedToId, setMovedToId] = useState<string | null>(null);
  const { data, error, isPending, refetch, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useGetSchemaChanges();
  const changes = data ? getLoadedSchemaChanges(data.pages) : [];
  const schemaChangeId = selectedId ?? changes[0]?.id ?? null;
  const isSelectedListed = changes.some((change) => change.id === schemaChangeId);
  const selected = useGetSchemaChange(
    { schemaChangeId: schemaChangeId ?? "" },
    { enabled: !!schemaChangeId }
  );

  // A link can select a schema change that the loaded pages do not reach yet; the list loads on to show it.
  const isSelectionToLoad =
    !!schemaChangeId && !isSelectedListed && selected.isSuccess && hasNextPage;
  useEffect(() => {
    if (isSelectionToLoad && !isFetchingNextPage) fetchNextPage();
  }, [isSelectionToLoad, isFetchingNextPage, fetchNextPage]);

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

  if (!schemaChangeId) {
    return (
      <NoDataFound
        title="No schema changes"
        message={`Branch ${branchName} has no schema change yet.`}
      />
    );
  }

  const count = data.pages.at(-1)?.count ?? changes.length;
  const select = (id: string) => {
    setMovedToId(null);
    setSelectedId(id);
  };

  return (
    <div className="flex min-h-0 grow flex-col lg:flex-row">
      <aside
        aria-label={`Schema changes of ${branchName}`}
        className="flex max-h-72 shrink-0 flex-col border-b lg:max-h-none lg:w-80 lg:border-r lg:border-b-0"
      >
        <InfiniteScroll
          hasNextPage={hasNextPage}
          onLoadMore={() => {
            if (!isFetchingNextPage) fetchNextPage();
          }}
          className="min-h-0 grow"
        >
          <SchemaChangeHistoryList
            changes={changes}
            selectedId={schemaChangeId}
            onSelect={select}
          />
          {isFetchingNextPage && (
            <div className="flex justify-center pb-3">
              <Spinner aria-label="Loading older schema changes" />
            </div>
          )}
        </InfiniteScroll>
      </aside>
      {/* Relative, so the visually hidden text inside stays inside this scrolling area. */}
      <article className="relative flex min-h-0 min-w-0 grow flex-col gap-4 overflow-auto px-4 py-4 sm:px-8">
        <SchemaChangeDetails
          key={schemaChangeId}
          schemaChangeId={schemaChangeId}
          onShowNewest={showNewest}
          onSelect={select}
          isTitleFocused={movedToId === schemaChangeId}
          navigation={
            <SchemaChangePager
              branchName={branchName}
              changes={changes}
              selectedId={schemaChangeId}
              count={count}
              hasNextPage={hasNextPage}
              isFetchingNextPage={isFetchingNextPage}
              loadNextPage={async () => {
                const result = await fetchNextPage({ cancelRefetch: false });
                return getLoadedSchemaChanges(result.data?.pages ?? []);
              }}
              onMove={(id) => {
                setMovedToId(id);
                setSelectedId(id);
              }}
            />
          }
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
