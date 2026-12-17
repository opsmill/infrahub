import { Command, useCommandState } from "cmdk";
import { useAtomValue } from "jotai";
import React from "react";

import { Icon } from "@/shared/components/display/icon";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { Skeleton } from "@/shared/components/loading/skeleton";
import { Badge } from "@/shared/components/ui/badge";
import { InfiniteTrigger } from "@/shared/components/utils/infinite-trigger";
import { useFormatDate } from "@/shared/context/date-preferences-context";
import { useDebounce } from "@/shared/hooks/useDebounce";
import { formatNumberDisplay } from "@/shared/utils/number";

import { IP_ADDRESS_GENERIC } from "@/entities/ipam/ip-addresses/domain/model/ip-address";
import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";
import { searchCaseSensitiveAtom } from "@/entities/navigation/stores/search-case-sensitive.atom";
import {
  SEARCH_BATCH_SIZE,
  useGetSearchAnywhere,
} from "@/entities/navigation/ui/queries/search-anywhere.query";
import { SearchAnywhereGroup } from "@/entities/navigation/ui/search-anywhere/search-anywhere-group";
import { SearchAnywhereItem } from "@/entities/navigation/ui/search-anywhere/search-anywhere-item";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { getSchemaObjectColumns } from "@/entities/nodes/object/ui/object-table/get-schema-object-columns";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";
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
    >
      {rows.map((node) => (
        <NodesOptions key={node.id} node={node} />
      ))}

      <InfiniteTrigger
        hasNextPage={hasNextPage && !isFetching && !isFetchNextPageError}
        onLoadMore={fetchNextPage}
        rootRef={viewportRef}
      />

      <SearchNodesListEnd
        isLoadingMore={isFetchingNextPage}
        hasMore={hasNextPage}
        hasFailed={isFetchNextPageError}
        count={rows.length}
      />
    </SearchAnywhereGroup>
  );
};

interface SearchNodesHeadingProps {
  count: number;
  hasMore: boolean;
}

const SearchNodesHeading = ({ count, hasMore }: SearchNodesHeadingProps) => (
  <span className="flex items-center gap-1.5">
    Objects{" "}
    <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-content-strong px-1.5 font-medium text-foreground-muted text-xxs tabular-nums leading-none">
      {formatNumberDisplay(count)}
      {hasMore && "+"}
    </span>
  </span>
);

interface SearchNodesListEndProps {
  isLoadingMore: boolean;
  hasMore: boolean;
  hasFailed: boolean;
  count: number;
}

const SearchNodesListEnd = ({
  isLoadingMore,
  hasMore,
  hasFailed,
  count,
}: SearchNodesListEndProps) => {
  if (isLoadingMore) return <LoadingIndicator className="my-2 text-sm" />;

  if (hasFailed) {
    return (
      <div className="flex h-10 items-center justify-center text-subtle-muted text-xs">
        Could not load more results
      </div>
    );
  }

  if (hasMore || count <= SEARCH_BATCH_SIZE) return null;

  return (
    <div className="flex h-10 items-center justify-center text-subtle-muted text-xs">
      End of results · {formatNumberDisplay(count)} objects
    </div>
  );
};

// Every result row splits its properties into this many equal-width slots, so the same slot lines up across rows of different kinds.
const PROPERTY_SLOT_COUNT = 7;

type NodesOptionsProps = {
  node: ObjectResult;
};

export const NodesOptions = ({ node }: NodesOptionsProps) => {
  const { schema } = useSchema(node.kind);
  const {
    data: objectDetailsData,
    isPending,
    error,
  } = useGetObject(
    {
      objectSchema: schema!,
      objectId: node.id,
      getRelationshipsVisible: (relationships) =>
        relationships.filter((rel) => rel.cardinality === "one"),
    },
    { refetchOnWindowFocus: false } // Otherwise every loaded row refetches at once.
  );

  if (!schema) return null;

  if (isPending) return <SearchResultNodeSkeleton />;

  if (error) return null;

  if (!objectDetailsData) return <div className="text-sm">No data found for this object</div>;

  const displayIpNamespace =
    isOfKind(IP_PREFIX_GENERIC, schema) || isOfKind(IP_ADDRESS_GENERIC, schema);

  const columns = getSchemaObjectColumns({
    schema,
    forListView: true,
    limit: displayIpNamespace ? PROPERTY_SLOT_COUNT - 1 : PROPERTY_SLOT_COUNT,
    forSearchAnywhere: true,
  });

  const url = getObjectDetailsUrl(objectDetailsData.__typename, objectDetailsData.id);
  const label = getNodeLabel(objectDetailsData);

  return (
    <SearchAnywhereItem to={url} value={url}>
      <Icon
        icon={schema.icon || "mdi:code-braces-box"}
        className="px-2 py-0.5 text-accent text-lg"
      />

      <div className="min-w-0 grow text-sm">
        <div className="flex justify-between">
          <span className="mr-1 min-w-0 truncate font-semibold text-accent" title={label}>
            {label}
          </span>

          <div className="inline-flex shrink-0 items-center gap-1">
            <Badge variant="blue" className="py-0 text-xxs">
              {schema.namespace}
            </Badge>
            <span className="mr-2 font-medium text-xxs">{schema.label}</span>
          </div>
        </div>

        <div
          className="mt-1 grid gap-x-4 text-foreground-muted"
          style={{ gridTemplateColumns: `repeat(${PROPERTY_SLOT_COUNT}, minmax(0, 1fr))` }}
        >
          {displayIpNamespace && (
            <NodeAttribute
              title={"IP Namespace"}
              value={{ node: objectDetailsData?.ip_namespace?.node ?? undefined }}
            />
          )}

          {columns
            .filter(({ name }) => !["name", "label"].includes(name))
            .map((column) => (
              <NodeAttribute
                key={column.name}
                title={column.label}
                kind={column.kind}
                value={objectDetailsData[column.name]}
              />
            ))}
        </div>
      </div>
    </SearchAnywhereItem>
  );
};

type NodeAttributeProps = {
  title: string;
  kind?: string;
  value:
    | { value: string | number | boolean | null }
    | { value: string | null; label: string; color: string }
    | { node: NodeCore }
    | { edges: Array<{ node: NodeCore }> };
};

const isEmptyValue = (value: unknown) => value === null || value === undefined || value === "";

export const NodeAttribute = ({ title, kind, value }: NodeAttributeProps) => {
  const { formatDate } = useFormatDate();

  const formatValue = (): string | number | boolean | React.ReactElement | null => {
    if ("node" in value && value.node) {
      return value.node ? getNodeLabel(value.node) : null;
    }

    if ("edges" in value && value.edges?.length > 0) {
      return value.edges.map(({ node }) => (node ? getNodeLabel(node) : "")).join(", ");
    }

    if ("value" in value && !isEmptyValue(value.value)) {
      switch (kind) {
        case ATTRIBUTE_KIND.BOOLEAN:
          return (
            <Icon
              icon={value.value ? "mdi:check" : "mdi:remove"}
              role="img"
              aria-label={value.value ? "True" : "False"}
              className="align-middle text-sm"
            />
          );
        case ATTRIBUTE_KIND.COLOR:
          return (
            <span
              className="inline-block size-3 rounded-sm align-middle"
              style={{ background: value.value as string }}
            />
          );
        case ATTRIBUTE_KIND.DATETIME: {
          const date = typeof value.value === "string" ? new Date(value.value) : new Date();
          return formatDate(date, "datetime");
        }
        case ATTRIBUTE_KIND.DROPDOWN: {
          if (!("color" in value)) return value.value;

          const color = value.color === "" ? "#f1f1f1" : value.color;
          return (
            <span
              className="inline-block max-w-full truncate rounded-sm px-1.5 align-top font-medium text-foreground"
              title={value.label}
              style={{ background: `${color}40` }}
            >
              {value.label}
            </span>
          );
        }
      }
      return value.value;
    }

    return null;
  };

  const formattedValue = formatValue();

  return (
    <div className="flex min-w-0 flex-col whitespace-nowrap text-xxs">
      <span className="truncate leading-3" title={title}>
        {title}
      </span>
      <span
        className="h-4 truncate font-medium text-foreground leading-4"
        title={
          typeof formattedValue === "string" || typeof formattedValue === "number"
            ? String(formattedValue)
            : undefined
        }
      >
        {isEmptyValue(formattedValue) ? "-" : formattedValue}
      </span>
    </div>
  );
};

export const SearchResultNodeSkeleton = () => {
  return (
    <Command.Item disabled className="flex w-full py-2">
      <Skeleton className="mx-1 mr-2 h-6 w-6 rounded-sm" />

      <div className="grow space-y-2">
        <div className="flex space-x-2">
          <Skeleton className="h-3 w-40" />
          <Skeleton className="h-3 w-20" />
        </div>
        <div className="space-y-1">
          <Skeleton className="h-3 max-w-xl" />
          <Skeleton className="h-3 max-w-xl" />
        </div>
      </div>
    </Command.Item>
  );
};
