import { Spinner } from "@infrahub/ui";
import React from "react";

import { SchemaChangeImpactStatus, SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { LoadFailedScreen } from "@/shared/components/errors/load-failed-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import UnauthorizedScreen from "@/shared/components/errors/unauthorized-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { isBranchNotFoundError } from "@/entities/diff/ui/diff-branch-not-found";
import type { SchemaChangeHistoryScope } from "@/entities/schema-changes/domain/model/schema-change";
import {
  findMainChangeStep,
  getMainChangesOnBranch,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import {
  getCalculationWarning,
  isImpactPending,
} from "@/entities/schema-changes/domain/rules/impact-calculation";
import { getLoadedSchemaChanges } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { FromMainHistoryGroup } from "@/entities/schema-changes/ui/from-main-history-group";
import { useSchemaChangesLocation } from "@/entities/schema-changes/ui/hooks/use-schema-changes-location";
import { MainChangeOnBranch } from "@/entities/schema-changes/ui/main-change-on-branch";
import { MergeOnMainBand } from "@/entities/schema-changes/ui/merge-on-main-band";
import {
  OperationTargetProvider,
  useOperationTarget,
} from "@/entities/schema-changes/ui/operation-target";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import {
  type ResultOnMain,
  ResultOnMainProvider,
  useMergeCheck,
  useResultOnMain,
} from "@/entities/schema-changes/ui/result-on-main";
import { SchemaChangeDetails } from "@/entities/schema-changes/ui/schema-change-details";
import {
  SchemaChangeHistoryProvider,
  useBranchReference,
  useSchemaChangeHistory,
} from "@/entities/schema-changes/ui/schema-change-history";
import { SchemaChangeHistoryList } from "@/entities/schema-changes/ui/schema-change-history-list";
import { SchemaChangePager } from "@/entities/schema-changes/ui/schema-change-pager";
import { SchemaChangesBranchProvider } from "@/entities/schema-changes/ui/schema-changes-branch";

interface SchemaChangesViewProps {
  rebaseAction: React.ReactNode;
  branchName: string;
  intro?: string;
  scope?: SchemaChangeHistoryScope;
}

function getMainHistoryMessage(
  { mainBranchName, result }: ResultOnMain,
  loadingSteps: boolean,
  canStartCheck: boolean
) {
  if (!canStartCheck && (!result || result.out_of_date))
    return `Infrahub cannot list the schema revisions of ${mainBranchName} that the merge would apply because there is no up-to-date result.`;
  if (!result)
    return `Run pre-merge schema checks to see which schema revisions from ${mainBranchName} the merge would apply.`;
  if (result.status === SchemaChangeImpactStatus.WAITING)
    return "Waiting for a worker to start the pre-merge schema checks…";
  if (result.status === SchemaChangeImpactStatus.RUNNING)
    return `Checking for schema revisions from ${mainBranchName}…`;
  if (result.status === SchemaChangeImpactStatus.FAILED)
    return `The pre-merge schema checks could not finish, so the schema revisions of ${mainBranchName} are not listed.`;
  if (result.out_of_date)
    return `Check again to see which schema revisions from ${mainBranchName} the merge would apply now.`;
  if (result.refusals.length > 0)
    return `The merge is blocked, so the checks did not list the schema revisions of ${mainBranchName}.`;
  if (loadingSteps) return `Loading schema revisions from ${mainBranchName}…`;
  if (result.steps.items.length < result.steps.count)
    return "Could not load all pre-merge schema check results.";
  return `No schema revisions from ${mainBranchName} to apply.`;
}

function MissingMainRevision() {
  const resultOnMain = useResultOnMain();
  const { query } = useMergeCheck();
  if (resultOnMain && (isImpactPending(resultOnMain.result?.status) || query.isLoadingSteps)) {
    return (
      <LoadingIndicator message={getMainHistoryMessage(resultOnMain, query.isLoadingSteps, true)} />
    );
  }

  let message =
    "Infrahub could not check whether the merge would still apply this schema revision.";
  if (resultOnMain?.result && !query.nextStepsError) {
    message =
      resultOnMain.result.status === SchemaChangeImpactStatus.FAILED
        ? getMainHistoryMessage(resultOnMain, false, true)
        : "The latest pre-merge schema checks no longer include this schema revision.";
  }
  return <NoDataFound title="Schema revision unavailable" message={message} />;
}

function SchemaChangesHistory({
  branchName,
  location,
}: {
  branchName: string;
  location: ReturnType<typeof useSchemaChangesLocation>;
}) {
  const { selectedId, setSelectedId, showNewest } = location;
  const { target, setTarget } = useOperationTarget();
  React.useEffect(() => {
    if (target && target.schemaChangeId !== selectedId) setTarget(null);
  }, [selectedId, target, setTarget]);
  // The schema change whose title takes the focus once it shows, after a move with the pager.
  const [movedToId, setMovedToId] = React.useState<string | null>(null);
  const { scope, query } = useSchemaChangeHistory();
  const isMergeScope = scope === "MERGE";
  const { data, error, isPending, refetch, hasNextPage, fetchNextPage, isFetchingNextPage } = query;
  const changes = data ? getLoadedSchemaChanges(data.pages) : [];
  const resultOnMain = useResultOnMain();
  const { merge, query: mergeQuery } = useMergeCheck();
  const here = useBranchReference();
  const historical = !!getCalculationWarning(resultOnMain?.result ?? null);
  const mainSteps =
    resultOnMain?.result?.status === SchemaChangeImpactStatus.DONE
      ? getMainChangesOnBranch(resultOnMain.result).steps
      : [];
  const selectedMainStep = findMainChangeStep(resultOnMain?.result ?? null, selectedId);
  const schemaChangeId = selectedId ?? changes[0]?.id ?? null;
  const selectedRow = changes.find((change) => change.id === schemaChangeId);
  const isSelectedListed = !!selectedRow;
  const [lastMainId, setLastMainId] = React.useState<string | null>(null);
  if (selectedMainStep && selectedId !== lastMainId) setLastMainId(selectedId);
  const missingMainStep =
    !!selectedId && lastMainId === selectedId && !isSelectedListed && !selectedMainStep;
  // A schema change of the default branch is read from the check, not from the history of the branch.
  const selected = useGetSchemaChange(
    { schemaChangeId: schemaChangeId ?? "" },
    { enabled: !!schemaChangeId && !selectedMainStep && !missingMainStep }
  );

  const isSelectionLeftOut =
    selected.data?.status === SchemaChangeStatus.STAGED ||
    (isMergeScope && !!selected.data && selected.data.status !== SchemaChangeStatus.APPLIED);
  // A link can select a schema change that the loaded pages do not reach yet; the list loads on to show it, until a page fails.
  const isSelectionToLoad =
    !!schemaChangeId &&
    !isSelectedListed &&
    !isSelectionLeftOut &&
    selected.isSuccess &&
    hasNextPage &&
    !error;
  React.useEffect(() => {
    if (isSelectionToLoad && !isFetchingNextPage) fetchNextPage();
  }, [isSelectionToLoad, isFetchingNextPage, fetchNextPage]);

  if (isPending) {
    return <LoadingIndicator message="Loading schema change history…" className="grow p-6" />;
  }

  if (error && isBranchNotFoundError(error)) {
    return (
      <NoDataFound
        title="Branch not available"
        message={`The branch ${branchName} no longer exists. Its schema history is unavailable.`}
      />
    );
  }

  if (error && !data) {
    return (
      <LoadFailedScreen
        message={`Could not load the schema change history: ${error.message}`}
        action={{ label: "Try again", onPress: () => refetch() }}
      />
    );
  }

  const revisions = changes.filter((change) => change.status === SchemaChangeStatus.APPLIED);
  const count = data?.pages.at(-1)?.revision_count ?? revisions.length;
  const selectedStatus = selectedRow?.status ?? selected.data?.status;
  const isAttempt =
    selectedStatus === SchemaChangeStatus.FAILED || selectedStatus === SchemaChangeStatus.RUNNING;
  const newestRevision = revisions[0];
  const select = (id: string) => {
    setMovedToId(null);
    setSelectedId(id);
  };

  return (
    // Once the header above scrolls away, the two columns fill the scrolling area and scroll apart.
    <div className="flex shrink-0 flex-col lg:h-full lg:flex-row">
      {(error || changes.length > 0 || mainSteps.length > 0 || (isMergeScope && resultOnMain)) && (
        <aside
          aria-label={`Schema change history of ${branchName}`}
          className="flex max-h-72 shrink-0 flex-col border-b lg:max-h-none lg:w-72 lg:border-r lg:border-b-0 xl:w-80"
        >
          <InfiniteScroll
            hasNextPage={hasNextPage && !error}
            onLoadMore={() => {
              if (!isFetchingNextPage && !error) fetchNextPage();
            }}
            className="min-h-0 grow"
          >
            {resultOnMain && mainSteps.length > 0 && (
              <FromMainHistoryGroup
                steps={mainSteps}
                historical={historical}
                mainBranchName={resultOnMain.mainBranchName}
                here={here}
                selectedId={selectedId}
                onSelect={select}
              />
            )}
            {isMergeScope && resultOnMain && mainSteps.length === 0 && (
              <p className="px-4 py-2 text-sm text-foreground-muted">
                {getMainHistoryMessage(
                  resultOnMain,
                  mergeQuery.isLoadingSteps,
                  merge.state === "OPEN" && merge.canStartCheck
                )}
              </p>
            )}
            {schemaChangeId && (
              <SchemaChangeHistoryList
                changes={changes}
                selectedId={schemaChangeId}
                onSelect={select}
                mergeCount={isMergeScope ? count : undefined}
              />
            )}
            {error && (
              <RetryNotice
                message={
                  query.isFetchNextPageError
                    ? "Could not load older schema revisions."
                    : "Could not refresh the schema change history."
                }
                isRetrying={query.isFetching}
                onRetry={() => (query.isFetchNextPageError ? fetchNextPage() : refetch())}
              />
            )}
            {isFetchingNextPage && (
              <div className="flex justify-center pb-3">
                <Spinner aria-label="Loading older schema revisions" />
              </div>
            )}
          </InfiniteScroll>
        </aside>
      )}
      {/* Relative, so the visually hidden text inside stays inside this scrolling area. */}
      <article className="relative flex min-w-0 grow flex-col gap-4 p-4 sm:p-6 lg:min-h-0 lg:overflow-auto">
        {selectedMainStep && resultOnMain?.result ? (
          <MainChangeOnBranch
            key={schemaChangeId}
            step={selectedMainStep}
            historical={historical}
            resultId={resultOnMain.result.id}
            branchName={branchName}
            mainBranchName={resultOnMain.mainBranchName}
            here={here}
          />
        ) : missingMainStep ? (
          <MissingMainRevision />
        ) : !schemaChangeId ? (
          <NoDataFound
            title="No schema revisions on this branch"
            message={
              <span className="flex max-w-prose flex-col items-center gap-1 text-center text-pretty">
                <span>Apply a schema change on {branchName} to add a schema revision here.</span>
                {isMergeScope && <span>A staged schema appears here only after you apply it.</span>}
              </span>
            }
          />
        ) : (
          <SchemaChangeDetails
            key={schemaChangeId}
            schemaChangeId={schemaChangeId}
            onShowNewest={
              newestRevision && newestRevision !== changes[0]
                ? () => select(newestRevision.id)
                : showNewest
            }
            newestIsAttempt={!newestRevision && changes.length > 0}
            titleRef={
              movedToId === schemaChangeId
                ? (title) => {
                    if (!title) return;
                    title.focus({ preventScroll: true });
                    setMovedToId(null);
                  }
                : undefined
            }
            navigation={
              !isMergeScope && isAttempt ? null : (
                <SchemaChangePager
                  branchName={branchName}
                  changes={revisions}
                  selectedId={schemaChangeId}
                  count={count}
                  hasNextPage={hasNextPage && revisions.length < count}
                  isFetchingNextPage={isFetchingNextPage}
                  isSelectionUnlisted={
                    !isSelectedListed && (isSelectionLeftOut || !hasNextPage || selected.isError)
                  }
                  loadNextPage={async () => {
                    const result = await fetchNextPage({ cancelRefetch: false });
                    return {
                      changes: getLoadedSchemaChanges(result.data?.pages ?? []).filter(
                        (change) => change.status === SchemaChangeStatus.APPLIED
                      ),
                      hasNextPage: result.hasNextPage && !result.isError,
                    };
                  }}
                  onMove={(id) => {
                    setMovedToId(id);
                    setSelectedId(id);
                  }}
                />
              )
            }
          />
        )}
      </article>
    </div>
  );
}

/** The schema changes of a branch, newest first, with the one selected in the URL. */
export function SchemaChangesView({
  rebaseAction,
  branchName,
  intro,
  scope = "BRANCH",
}: SchemaChangesViewProps) {
  const { isAuthenticated } = useAuth();
  const location = useSchemaChangesLocation(branchName);

  const description = intro && <p className="px-4 py-2.5 text-sm text-foreground-muted">{intro}</p>;

  if (!isAuthenticated) {
    return (
      <>
        {description && <div className="shrink-0 border-b">{description}</div>}
        <UnauthorizedScreen
          message="Sign in to view this branch’s schema change history."
          defaultOpen
        />
      </>
    );
  }

  return (
    <SchemaChangesBranchProvider branchName={branchName}>
      <SchemaChangeHistoryProvider branchName={branchName} scope={scope}>
        <ResultOnMainProvider
          key={branchName}
          branchName={branchName}
          isShownWhenNotChecked={scope === "MERGE"}
        >
          <OperationTargetProvider>
            <div className={intro ? "shrink-0 border-b" : "shrink-0 border-b pt-4 empty:hidden"}>
              {description}
              <MergeOnMainBand rebaseAction={rebaseAction} branchName={branchName} />
            </div>
            <SchemaChangesHistory branchName={branchName} location={location} />
          </OperationTargetProvider>
        </ResultOnMainProvider>
      </SchemaChangeHistoryProvider>
    </SchemaChangesBranchProvider>
  );
}
