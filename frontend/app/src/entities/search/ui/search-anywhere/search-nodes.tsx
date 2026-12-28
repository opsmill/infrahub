import { useCommandState } from "cmdk";
import { useAtomValue } from "jotai";
import React from "react";

import { CountBadge } from "@/shared/components/display/count-badge";
import Kbd, { MODIFIER_KEY } from "@/shared/components/ui/kbd";
import { InfiniteTrigger } from "@/shared/components/utils/infinite-trigger";
import { useDebounce } from "@/shared/hooks/useDebounce";

import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import type { ObjectResult } from "@/entities/search/domain/model/search-result";
import { searchCaseSensitiveAtom } from "@/entities/search/stores/search-case-sensitive.atom";
import {
  SEARCH_BATCH_SIZE,
  useGetSearchAnywhere,
} from "@/entities/search/ui/queries/search-anywhere.query";
import {
  OpenedFromSearchDialogState,
  useSearchResultsUrl,
} from "@/entities/search/ui/routing/search-results-urls";
import { SearchAnywhereGroup } from "@/entities/search/ui/search-anywhere/search-anywhere-group";
import { SearchAnywhereItem } from "@/entities/search/ui/search-anywhere/search-anywhere-item";
import { SearchListEnd } from "@/entities/search/ui/search-list-end";
import { SearchResultNodeContent } from "@/entities/search/ui/search-result-node";

export const SearchNodes = () => {
  const query = useCommandState((state) => state.search);
  const queryDebounced = useDebounce(query.trim(), 300);
  const caseSensitive = useAtomValue(searchCaseSensitiveAtom);
  const viewportRef = React.useRef<HTMLDivElement>(null);

  const {
    data,
    isPending,
    isFetching,
    isFetchingNextPage,
    hasNextPage,
    fetchNextPage,
    isFetchNextPageError,
  } = useGetSearchAnywhere(
    { search: queryDebounced, caseSensitive },
    { enabled: !!queryDebounced }
  );

  const rows = data?.matchingObjects ?? [];

  if (query.trim() === "") return null;

  if (isPending) {
    return (
      <SearchAnywhereGroup heading="Objects">
        <SearchAnywhereItem to="" disabled>
          Loading...
        </SearchAnywhereItem>
      </SearchAnywhereGroup>
    );
  }

  if (rows.length === 0) return null;

  return (
    <SearchAnywhereGroup
      heading={<SearchNodesHeading count={rows.length} hasMore={hasNextPage} />}
      className="min-h-26 shrink"
      viewportRef={viewportRef}
      footer={
        // Not debounced, so the row opens the same search as Cmd+Enter in the field.
        hasNextPage && <ViewAllSearchResults search={query.trim()} caseSensitive={caseSensitive} />
      }
      listEnd={
        <SearchListEnd
          isLoadingMore={isFetchingNextPage}
          hasFailed={isFetchNextPageError}
          hasMore={hasNextPage}
          loadedCount={rows.length}
          batchSize={SEARCH_BATCH_SIZE}
        />
      }
    >
      {rows.map((node) => (
        <NodesOptions key={node.id} node={node} />
      ))}

      <InfiniteTrigger
        hasNextPage={hasNextPage && !isFetching && !isFetchNextPageError}
        onLoadMore={fetchNextPage}
        rootRef={viewportRef}
      />
    </SearchAnywhereGroup>
  );
};

interface ViewAllSearchResultsProps {
  search: string;
  caseSensitive: boolean;
}

const ViewAllSearchResults = ({ search, caseSensitive }: ViewAllSearchResultsProps) => {
  const resultsUrl = useSearchResultsUrl();
  return (
    <SearchAnywhereItem
      to={resultsUrl({ search, caseSensitive })}
      state={OpenedFromSearchDialogState}
      value="view-all-search-results"
      aria-keyshortcuts="Meta+Enter Control+Enter"
      className="justify-between text-foreground-muted"
    >
      <span className="min-w-0 truncate">
        View all results for <q className="font-medium text-foreground">{search}</q>
      </span>
      <Kbd keys={[MODIFIER_KEY, "enter"]} className="shrink-0" />
    </SearchAnywhereItem>
  );
};

interface SearchNodesHeadingProps {
  count: number;
  hasMore: boolean;
}

const SearchNodesHeading = ({ count, hasMore }: SearchNodesHeadingProps) => (
  <span className="flex items-center gap-1.5">
    Objects <CountBadge variant="pill" count={count} hasMore={hasMore} />
  </span>
);

type NodesOptionsProps = {
  node: ObjectResult;
};

export const NodesOptions = ({ node }: NodesOptionsProps) => {
  const objectUrls = useObjectUrls();

  const { schema } = useSchema(node.kind);

  if (!schema) return null;

  const url = objectUrls.details(node.kind, node.id);

  // Selectable while its details load, so Enter does not skip the row and open the next one.
  return (
    <SearchAnywhereItem to={url} value={url}>
      <SearchResultNodeContent node={node} schema={schema} />
    </SearchAnywhereItem>
  );
};
