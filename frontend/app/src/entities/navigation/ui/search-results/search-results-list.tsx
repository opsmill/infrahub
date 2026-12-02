import { Button, Card, CardHeader, ScrollArea } from "@infrahub/ui";
import React from "react";

import { Col, Row } from "@/shared/components/container";
import { CountBadge } from "@/shared/components/display/count-badge";
import { Icon } from "@/shared/components/display/icon";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { InfiniteTrigger } from "@/shared/components/utils/infinite-trigger";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";
import {
  SEARCH_RESULTS_BATCH_SIZE,
  useGetSearchResults,
} from "@/entities/navigation/ui/queries/get-search-results.query";
import { useGetSearchResultsCount } from "@/entities/navigation/ui/queries/get-search-results-count.query";
import { SearchResultLink } from "@/entities/navigation/ui/search-results/search-result-link";

interface SearchResultsListProps {
  search: string;
  caseSensitive: boolean;
  listRef: React.RefObject<HTMLUListElement | null>;
  onExitTop: () => void;
}

export function SearchResultsList({
  search,
  caseSensitive,
  listRef,
  onExitTop,
}: SearchResultsListProps) {
  const viewportRef = React.useRef<HTMLDivElement>(null);
  const {
    data,
    error,
    isPending,
    isPlaceholderData,
    refetch,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage,
    isFetchNextPageError,
  } = useGetSearchResults({ search, caseSensitive });
  const { data: totalCount } = useGetSearchResultsCount({ search, caseSensitive });

  if (search === "") {
    return (
      <NoDataFound
        title="No search text"
        message="Type a name, an IP address or any other attribute value in the search field."
        icon={<Icon icon="mdi:magnify" className="mb-2 text-3xl" />}
      />
    );
  }

  if (isPending) return <LoadingIndicator className="p-8" />;

  if (error && !data) {
    return (
      <Col role="alert" className="items-center gap-2 p-8 text-sm">
        <span>
          Could not search for “{search}”: {error.message}
        </span>
        <Button variant="outline" size="xs" onPress={() => refetch()}>
          Try again
        </Button>
      </Col>
    );
  }

  const matchingObjects = data.pages.flatMap((batch) => batch.matchingObjects);
  const parentPrefixes = data.pages[0]?.parentPrefixes ?? null;

  return (
    <ScrollArea ref={viewportRef} className="min-h-0 grow">
      <Col
        aria-busy={isPlaceholderData}
        className={classNames("items-stretch gap-4 p-4", isPlaceholderData && "opacity-60")}
      >
        {parentPrefixes && (
          <SearchResultsCard title="Parent prefixes" count={parentPrefixes.length}>
            {parentPrefixes.length === 0 ? (
              <EmptyMessage>No prefix contains this address.</EmptyMessage>
            ) : (
              <SearchResultsLinks nodes={parentPrefixes} onExitTop={onExitTop} />
            )}
          </SearchResultsCard>
        )}

        <SearchResultsCard title="Objects" count={totalCount}>
          {matchingObjects.length === 0 ? (
            <EmptyMessage>
              No objects match “{search}”.{" "}
              {caseSensitive
                ? "Turn off case sensitivity, or search for part of a value."
                : "Search for part of a name, an IP address or another attribute value."}
            </EmptyMessage>
          ) : (
            <>
              <SearchResultsLinks
                nodes={matchingObjects}
                listRef={listRef}
                onExitTop={parentPrefixes ? undefined : onExitTop}
              />

              <InfiniteTrigger
                hasNextPage={hasNextPage && !isFetchingNextPage && !isFetchNextPageError}
                onLoadMore={fetchNextPage}
                rootRef={viewportRef}
              />

              <SearchResultsListEnd
                isLoadingMore={isFetchingNextPage}
                hasFailed={isFetchNextPageError}
                hasMore={hasNextPage}
                count={totalCount ?? matchingObjects.length}
                loadedCount={matchingObjects.length}
                onRetry={() => fetchNextPage()}
              />
            </>
          )}
        </SearchResultsCard>
      </Col>
    </ScrollArea>
  );
}

interface SearchResultsCardProps {
  title: string;
  count?: number;
  children: React.ReactNode;
}

function SearchResultsCard({ title, count, children }: SearchResultsCardProps) {
  const headingId = React.useId();

  return (
    <Card role="region" aria-labelledby={headingId}>
      <CardHeader className="flex items-center gap-2">
        <h2 id={headingId}>{title}</h2>
        {count !== undefined && <CountBadge variant="pill" count={count} />}
      </CardHeader>

      <div className="p-1">{children}</div>
    </Card>
  );
}

const EmptyMessage = ({ children }: { children: React.ReactNode }) => (
  <p className="px-2 py-3 text-foreground-muted text-sm">{children}</p>
);

interface SearchResultsLinksProps {
  nodes: ObjectResult[];
  listRef?: React.Ref<HTMLUListElement>;
  onExitTop?: () => void;
}

// Arrow keys move between the rows, which stay links so that a row opens in a new tab with Cmd+Enter or Ctrl+Enter.
function SearchResultsLinks({ nodes, listRef, onExitTop }: SearchResultsLinksProps) {
  const moveFocus = (event: React.KeyboardEvent<HTMLUListElement>) => {
    const links = Array.from(event.currentTarget.querySelectorAll("a"));
    const index = links.indexOf(document.activeElement as HTMLAnchorElement);
    if (index === -1) return;

    const nextIndex = {
      ArrowDown: index + 1,
      ArrowUp: index - 1,
      Home: 0,
      End: links.length - 1,
    }[event.key];
    if (nextIndex === undefined) return;

    event.preventDefault();
    if (nextIndex < 0) {
      onExitTop?.();
      return;
    }
    links[Math.min(nextIndex, links.length - 1)]?.focus();
  };

  return (
    <ul ref={listRef} onKeyDown={moveFocus}>
      {nodes.map((node) => (
        <SearchResultLink key={node.id} node={node} />
      ))}
    </ul>
  );
}

interface SearchResultsListEndProps {
  isLoadingMore: boolean;
  hasFailed: boolean;
  hasMore: boolean;
  count: number;
  loadedCount: number;
  onRetry: () => void;
}

function SearchResultsListEnd({
  isLoadingMore,
  hasFailed,
  hasMore,
  count,
  loadedCount,
  onRetry,
}: SearchResultsListEndProps) {
  if (isLoadingMore) {
    return (
      <LoadingIndicator role="status" message="Loading more objects…" className="h-10 text-xs" />
    );
  }

  if (hasFailed) {
    return (
      <Row role="alert" className="h-10 justify-center gap-2 text-foreground-muted text-xs">
        Could not load more objects.
        <Button variant="outline" size="xs" onPress={onRetry}>
          Try again
        </Button>
      </Row>
    );
  }

  if (hasMore || loadedCount <= SEARCH_RESULTS_BATCH_SIZE) return null;

  return (
    <Row className="h-10 justify-center text-subtle-muted text-xs">
      End of results · {formatNumberDisplay(count)} objects
    </Row>
  );
}
