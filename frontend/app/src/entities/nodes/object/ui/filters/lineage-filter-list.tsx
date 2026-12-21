import { Autocomplete, ListBox, ListBoxItem, ListBoxLoadMoreItem } from "@infrahub/ui";
import React from "react";
import { Collection } from "react-aria-components";

import ErrorScreen from "@/shared/components/errors/error-screen";
import { debounce } from "@/shared/utils/common";

import type { FilterNode } from "@/entities/nodes/filters/domain/model/filter";
import {
  LINEAGE_FILTER_PEERS,
  type LineageFilterKey,
} from "@/entities/nodes/filters/domain/model/lineage-filter";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { MetadataNodeName } from "@/entities/nodes/object/ui/metadata/metadata-node-link";
import { useRelationships } from "@/entities/nodes/relationships/ui/queries/get-relationships.query";

const SEARCH_DEBOUNCE_MS = 300;

const LINEAGE_FILTER_NOUNS: Record<LineageFilterKey, { label: string; plural: string }> = {
  owner: { label: "Owners", plural: "owners" },
  source: { label: "Sources", plural: "sources" },
};

interface LineageFilterListProps {
  lineageKey: LineageFilterKey;
  selectedId: string | null;
  onSelect: (node: FilterNode) => void;
}

export function LineageFilterList({ lineageKey, selectedId, onSelect }: LineageFilterListProps) {
  const [search, setSearch] = React.useState("");
  const setSearchDebounced = debounce(setSearch, SEARCH_DEBOUNCE_MS);
  const { data, error, isPending, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useRelationships({ peer: LINEAGE_FILTER_PEERS[lineageKey], search });
  const { label, plural } = LINEAGE_FILTER_NOUNS[lineageKey];

  if (error && !data) return <ErrorScreen message={error.message} />;

  const nodes = data?.pages.flat() ?? [];

  return (
    <div className="min-h-0 w-80 overflow-hidden rounded-md border border-border-strong bg-input">
      <Autocomplete onInputChange={setSearchDebounced}>
        <ListBox
          aria-label={label}
          selectionMode="single"
          disallowEmptySelection
          selectedKeys={selectedId ? [selectedId] : []}
          onSelectionChange={(keys) => {
            if (keys === "all") return;

            const node = nodes.find(({ id }) => keys.has(id));
            if (node) onSelect({ id: node.id, display_label: getNodeLabel(node) });
          }}
          emptyMessage={isPending ? undefined : `No ${plural} found`}
          className="max-h-72"
        >
          <Collection items={nodes}>
            {(node) => (
              <ListBoxItem id={node.id} textValue={getNodeLabel(node)}>
                <MetadataNodeName node={node} />
              </ListBoxItem>
            )}
          </Collection>
          {(isPending || hasNextPage) && (
            <ListBoxLoadMoreItem
              isLoading={isPending || isFetchingNextPage}
              onLoadMore={fetchNextPage}
            />
          )}
        </ListBox>
      </Autocomplete>
    </div>
  );
}
