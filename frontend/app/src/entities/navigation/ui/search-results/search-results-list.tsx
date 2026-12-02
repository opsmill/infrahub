import { Button, Card, CardHeader, ScrollArea } from "@infrahub/ui";
import React from "react";
import * as R from "remeda";

import { Col } from "@/shared/components/container";
import { CountBadge } from "@/shared/components/display/count-badge";
import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { InfiniteTrigger } from "@/shared/components/utils/infinite-trigger";
import { classNames } from "@/shared/utils/common";

import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";
import {
  SEARCH_RESULTS_BATCH_SIZE,
  useGetSearchResults,
} from "@/entities/navigation/ui/queries/get-search-results.query";
import { SearchResultNodeSummarySkeleton } from "@/entities/navigation/ui/search-anywhere/search-result-node";
import { SearchListEnd } from "@/entities/navigation/ui/search-list-end";
import { SearchResultLink } from "@/entities/navigation/ui/search-results/search-result-link";

const SKELETON_ROWS = 8;

interface SearchResultsListProps {
  search: string;
  caseSensitive: boolean;
  resultsRef: React.RefObject<HTMLDivElement | null>;
  onExitTop: () => void;
}

export function SearchResultsList({
  search,
  caseSensitive,
  resultsRef,
  onExitTop,
}: SearchResultsListProps) {
  const viewportRef = React.useRef<HTMLDivElement>(null);
  const {
    data,
    error,
    isPending,
    isFetching,
    isPlaceholderData,
    refetch,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage,
    isFetchNextPageError,
  } = useGetSearchResults({ search, caseSensitive });

  // A new search opens at the top of its results, as the previous rows stay mounted while it loads.
  React.useLayoutEffect(() => {
    if (!isPlaceholderData) viewportRef.current?.scrollTo({ top: 0 });
  }, [search, caseSensitive, isPlaceholderData]);

  if (search === "") {
    return (
      <NoDataFound
        title="No search text"
        message="Type a name, an IP address or any other attribute value in the search field."
        icon={<Icon icon="mdi:magnify" className="mb-2 text-3xl" />}
      />
    );
  }

  if (isPending) return <SearchResultsSkeleton />;

  if (error && !data) {
    return (
      <div role="alert" className="flex flex-1 flex-col">
        <ErrorScreen
          message={
            <Col className="items-center">
              <span className="wrap-anywhere">
                Could not search for “{search}”: {error.message}
              </span>
              <Button variant="outline" size="xs" onPress={() => refetch()}>
                Try again
              </Button>
            </Col>
          }
        />
      </div>
    );
  }

  // Offsets shift when nodes change between two batches, so a node can come back in the next batch.
  const matchingObjects = R.uniqueBy(
    data.pages.flatMap((batch) => batch.matchingObjects),
    (node) => node.id
  );
  const parentPrefixes = data.pages[0]?.parentPrefixes ?? null;

  return (
    <ScrollArea ref={viewportRef} className="min-h-0 grow">
      <Col
        ref={resultsRef}
        aria-busy={isPlaceholderData}
        onKeyDown={(event) => moveFocusBetweenResults(event, onExitTop)}
        className={classNames("gap-4 p-4", isPlaceholderData && "opacity-60")}
      >
        {parentPrefixes && (
          <SearchResultsCard title="Parent prefixes" count={parentPrefixes.length}>
            {parentPrefixes.length === 0 ? (
              <EmptyMessage>No containing prefixes found.</EmptyMessage>
            ) : (
              <SearchResultsLinks nodes={parentPrefixes} />
            )}
          </SearchResultsCard>
        )}

        <SearchResultsCard
          title="Objects"
          count={isPlaceholderData ? undefined : matchingObjects.length}
          hasMore={hasNextPage}
        >
          {matchingObjects.length === 0 && isPlaceholderData && <SearchResultsSkeletonRows />}

          {matchingObjects.length === 0 && !isPlaceholderData && (
            <EmptyMessage>
              No objects match “{search}”.{" "}
              {caseSensitive
                ? "Turn off case sensitivity, or search for part of a value."
                : "Search for part of a name, an IP address or another attribute value."}
            </EmptyMessage>
          )}

          {matchingObjects.length > 0 && (
            <>
              <SearchResultsLinks nodes={matchingObjects} />

              <InfiniteTrigger
                hasNextPage={hasNextPage && !isFetching && !isFetchNextPageError}
                onLoadMore={fetchNextPage}
                rootRef={viewportRef}
              />

              <SearchListEnd
                isLoadingMore={isFetchingNextPage}
                hasFailed={isFetchNextPageError}
                // The rows of the previous search do not end the results of the new one.
                hasMore={hasNextPage || isPlaceholderData}
                loadedCount={matchingObjects.length}
                batchSize={SEARCH_RESULTS_BATCH_SIZE}
                onRetry={() => fetchNextPage()}
              />
            </>
          )}
        </SearchResultsCard>
      </Col>
    </ScrollArea>
  );
}

const SearchResultsSkeleton = () => (
  <Col aria-busy className="p-4">
    <SearchResultsCard title="Objects">
      <SearchResultsSkeletonRows />
    </SearchResultsCard>
  </Col>
);

const SearchResultsSkeletonRows = () => (
  <ul>
    {Array.from({ length: SKELETON_ROWS }, (_, index) => (
      <li key={index} className="flex min-h-16 items-center gap-2 px-2 py-1.5">
        <SearchResultNodeSummarySkeleton />
      </li>
    ))}
  </ul>
);

interface SearchResultsCardProps {
  title: string;
  count?: number;
  hasMore?: boolean;
  children: React.ReactNode;
}

function SearchResultsCard({ title, count, hasMore, children }: SearchResultsCardProps) {
  const headingId = React.useId();

  return (
    <Card role="region" aria-labelledby={headingId}>
      <CardHeader className="flex items-center gap-2">
        <h2 id={headingId}>{title}</h2>
        {count !== undefined && <CountBadge variant="pill" count={count} hasMore={hasMore} />}
      </CardHeader>

      <div className="p-1">{children}</div>
    </Card>
  );
}

const EmptyMessage = ({ children }: { children: React.ReactNode }) => (
  <p className="wrap-anywhere px-2 py-3 text-foreground-muted text-sm">{children}</p>
);

const SearchResultsLinks = ({ nodes }: { nodes: ObjectResult[] }) => (
  <ul>
    {nodes.map((node) => (
      <SearchResultLink key={node.id} node={node} />
    ))}
  </ul>
);

const ResultStepByKey: ReadonlyMap<string, number> = new Map([
  ["ArrowDown", 1],
  ["ArrowUp", -1],
]);

// The rows stay links so that Cmd+Enter or Ctrl+Enter opens one in a new tab.
function moveFocusBetweenResults(event: React.KeyboardEvent<HTMLElement>, onExitTop: () => void) {
  const links: Element[] = Array.from(event.currentTarget.querySelectorAll("a"));
  const active = document.activeElement;
  const index = active ? links.indexOf(active) : -1;
  const step = ResultStepByKey.get(event.key);
  if (index === -1 || step === undefined) return;

  event.preventDefault();
  const nextIndex = index + step;
  if (nextIndex < 0) {
    onExitTop();
    return;
  }
  const nextLink = links[Math.min(nextIndex, links.length - 1)];
  if (nextLink instanceof HTMLElement) nextLink.focus();
}
