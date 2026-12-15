import { Button, Spinner } from "@infrahub/ui";
import { type ReactNode, useEffect, useState } from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { Col } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import UnauthorizedScreen from "@/shared/components/errors/unauthorized-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { getLoadedSchemaChanges } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { useSchemaChangesLocation } from "@/entities/schema-changes/ui/hooks/use-schema-changes-location";
import {
  MERGE_ENTRY_ID,
  MergeEntryDetails,
  MergeEntryRow,
} from "@/entities/schema-changes/ui/merge-entry";
import { MergeOnMainBand } from "@/entities/schema-changes/ui/merge-on-main-band";
import { OperationTargetProvider } from "@/entities/schema-changes/ui/operation-target";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { useGetSchemaChanges } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { ResultOnMainProvider } from "@/entities/schema-changes/ui/result-on-main";
import { SchemaChangeDetails } from "@/entities/schema-changes/ui/schema-change-details";
import { SchemaChangeHistoryList } from "@/entities/schema-changes/ui/schema-change-history-list";
import { SchemaChangePager } from "@/entities/schema-changes/ui/schema-change-pager";
import { SchemaChangesBranchProvider } from "@/entities/schema-changes/ui/schema-changes-branch";

interface SchemaChangesViewProps {
  branchName: string;
  /** The line that says what the view lists, above the overview of the merge. */
  intro: ReactNode;
  /** Whether the history lists the staged schema change and offers to apply, recalculate or discard it. Default true. */
  includeStaged?: boolean;
  /** Whether each revision says that the merge into the default branch was not checked when no result is stored, as a proposed change does. Default false. */
  isMergeCheckExpected?: boolean;
  /** Whether the history starts with the merge into the default branch, selected by default, as a proposed change does. Default false. */
  hasMergeEntry?: boolean;
}

function SchemaChangesHistory({
  branchName,
  includeStaged,
  hasMergeEntry,
}: Pick<Required<SchemaChangesViewProps>, "branchName" | "includeStaged" | "hasMergeEntry">) {
  const { selectedId, setSelectedId, showNewest } = useSchemaChangesLocation(branchName);
  const defaultBranch = useDefaultBranch();
  // The schema change whose title takes the focus once it shows, after a move with the pager.
  const [movedToId, setMovedToId] = useState<string | null>(null);
  const { data, error, isPending, refetch, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useGetSchemaChanges({ branchName, includeStaged });
  const changes = data ? getLoadedSchemaChanges(data.pages) : [];
  const isMergeEntryShown = hasMergeEntry && changes.length > 0;
  const schemaChangeId =
    selectedId ?? (isMergeEntryShown ? MERGE_ENTRY_ID : (changes[0]?.id ?? null));
  const isMergeSelected = isMergeEntryShown && schemaChangeId === MERGE_ENTRY_ID;
  const isSelectedListed =
    isMergeSelected || changes.some((change) => change.id === schemaChangeId);
  const selected = useGetSchemaChange(
    { schemaChangeId: schemaChangeId ?? "" },
    { enabled: !!schemaChangeId && !isMergeSelected }
  );

  // A history without the staged schema change never lists it, however far it loads.
  const isSelectionLeftOut = !includeStaged && selected.data?.status === SchemaChangeStatus.STAGED;
  // A link can select a schema change that the loaded pages do not reach yet; the list loads on to show it.
  const isSelectionToLoad =
    !!schemaChangeId &&
    !isSelectedListed &&
    !isSelectionLeftOut &&
    selected.isSuccess &&
    hasNextPage;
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
        message={
          <span className="flex max-w-prose flex-col items-center gap-1 text-pretty text-center">
            <span>Branch {branchName} has no schema change yet.</span>
            <span>Each change to the schema of the branch adds one here.</span>
            {!includeStaged && (
              <span>This list leaves out a staged schema, which applies to the branch only.</span>
            )}
          </span>
        }
      />
    );
  }

  const count = data.pages.at(-1)?.count ?? changes.length;
  const select = (id: string) => {
    setMovedToId(null);
    setSelectedId(id);
  };
  const pager = (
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
      leadingEntry={
        isMergeEntryShown
          ? { id: MERGE_ENTRY_ID, label: `Merge into ${defaultBranch?.name ?? "main"}` }
          : undefined
      }
    />
  );

  return (
    // Once the header above scrolls away, the two columns fill the scrolling area and scroll apart.
    <div className="flex shrink-0 flex-col lg:h-full lg:flex-row">
      <aside
        aria-label={`Schema changes of ${branchName}`}
        className="flex max-h-72 shrink-0 flex-col border-b lg:max-h-none lg:w-72 lg:border-r lg:border-b-0 xl:w-80"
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
            leadingEntry={
              isMergeEntryShown && (
                <MergeEntryRow
                  count={count}
                  isSelected={isMergeSelected}
                  onSelect={() => select(MERGE_ENTRY_ID)}
                />
              )
            }
          />
          {isFetchingNextPage && (
            <div className="flex justify-center pb-3">
              <Spinner aria-label="Loading older schema changes" />
            </div>
          )}
        </InfiniteScroll>
      </aside>
      {/* Relative, so the visually hidden text inside stays inside this scrolling area. */}
      <article className="relative flex min-w-0 grow flex-col gap-4 p-4 sm:p-6 lg:min-h-0 lg:overflow-auto">
        {isMergeSelected ? (
          <MergeEntryDetails
            branchName={branchName}
            isTitleFocused={movedToId === MERGE_ENTRY_ID}
            navigation={pager}
            onOpen={select}
          />
        ) : (
          <SchemaChangeDetails
            key={schemaChangeId}
            schemaChangeId={schemaChangeId}
            includeStaged={includeStaged}
            onShowNewest={() => {
              const newestId = changes[0]?.id;
              if (isMergeEntryShown && newestId) select(newestId);
              else showNewest();
            }}
            isTitleFocused={movedToId === schemaChangeId}
            navigation={pager}
          />
        )}
      </article>
    </div>
  );
}

/** The schema changes of a branch, newest first, with the one selected in the URL. */
export function SchemaChangesView({
  branchName,
  intro,
  includeStaged = true,
  isMergeCheckExpected = false,
  hasMergeEntry = false,
}: SchemaChangesViewProps) {
  const { isAuthenticated } = useAuth();

  if (!isAuthenticated) {
    return (
      <>
        <div className="shrink-0 border-b">{intro}</div>
        <UnauthorizedScreen message="Log in to view the schema changes of a branch." defaultOpen />
      </>
    );
  }

  return (
    <SchemaChangesBranchProvider branchName={branchName}>
      <ResultOnMainProvider branchName={branchName} isShownWhenNotChecked={isMergeCheckExpected}>
        <OperationTargetProvider>
          <div className="shrink-0 border-b">
            {intro}
            <MergeOnMainBand branchName={branchName} includeStaged={includeStaged} />
          </div>
          <SchemaChangesHistory
            branchName={branchName}
            includeStaged={includeStaged}
            hasMergeEntry={hasMergeEntry}
          />
        </OperationTargetProvider>
      </ResultOnMainProvider>
    </SchemaChangesBranchProvider>
  );
}
