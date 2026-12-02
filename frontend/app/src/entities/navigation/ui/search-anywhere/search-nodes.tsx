import { useCommandState } from "cmdk";
import { useAtomValue } from "jotai";
import React from "react";

import { CountBadge } from "@/shared/components/display/count-badge";
import Kbd, { MODIFIER_KEY } from "@/shared/components/ui/kbd";
import { InfiniteTrigger } from "@/shared/components/utils/infinite-trigger";
import { useDebounce } from "@/shared/hooks/useDebounce";

import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";
import { searchCaseSensitiveAtom } from "@/entities/navigation/stores/search-case-sensitive.atom";
import {
  SEARCH_BATCH_SIZE,
  useGetSearchAnywhere,
} from "@/entities/navigation/ui/queries/search-anywhere.query";
import { getSearchResultsUrl } from "@/entities/navigation/ui/routing/search-results-urls";
import { SearchAnywhereGroup } from "@/entities/navigation/ui/search-anywhere/search-anywhere-group";
import { SearchAnywhereItem } from "@/entities/navigation/ui/search-anywhere/search-anywhere-item";
import { SearchResultNodeContent } from "@/entities/navigation/ui/search-anywhere/search-result-node";
import { SearchListEnd } from "@/entities/navigation/ui/search-list-end";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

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
        // The typed text, as Cmd+Enter in the field opens the same search.
        hasNextPage && <ViewAllSearchResults search={query.trim()} caseSensitive={caseSensitive} />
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

      <SearchListEnd
        isLoadingMore={isFetchingNextPage}
        hasFailed={isFetchNextPageError}
        hasMore={hasNextPage}
        loadedCount={rows.length}
        totalCount={rows.length}
        batchSize={SEARCH_BATCH_SIZE}
      />
    </SearchAnywhereGroup>
  );
};

interface ViewAllSearchResultsProps {
  search: string;
  caseSensitive: boolean;
}

const ViewAllSearchResults = ({ search, caseSensitive }: ViewAllSearchResultsProps) => (
  <SearchAnywhereItem
    to={getSearchResultsUrl({ search, caseSensitive })}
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
  const { schema } = useSchema(node.kind);

  if (!schema) return null;

  return <NodeOption node={node} schema={schema} />;
};

type NodeOptionProps = {
  node: ObjectResult;
  schema: ModelSchema;
};

// The row can be selected while its details load, so Enter opens the first match as soon as it is listed.
const NodeOption = ({ node, schema }: NodeOptionProps) => {
  const url = getObjectDetailsUrl(node.kind, node.id);

  return (
    <SearchAnywhereItem to={url} value={url}>
      <SearchResultNodeContent node={node} schema={schema} />
    </SearchAnywhereItem>
  );
};
