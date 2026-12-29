import { Spinner } from "@infrahub/ui";
import React from "react";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import ErrorScreen from "@/shared/components/errors/error-screen";
import {
  ComboboxEmpty,
  ComboboxItem,
  ComboboxList,
  type ComboboxListProps,
  ComboboxLoadMoreItem,
} from "@/shared/components/ui/combobox";
import { debounce } from "@/shared/utils/common";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useObjects } from "@/entities/nodes/object/ui/queries/get-objects.query";
import type { TemplateSchema } from "@/entities/schema/domain/model/schema";

export interface ObjectTemplateAutocompleteProps extends Omit<ComboboxListProps, "onSelect"> {
  templateSchema: TemplateSchema;
  onSelect: (node: NodeObject) => void;
}

export function ObjectTemplateAutocomplete({
  templateSchema,
  onSelect,
  ...props
}: ObjectTemplateAutocompleteProps) {
  const [search, setSearch] = React.useState("");
  const { data, isPending, error, hasNextPage, fetchNextPage, isFetchingNextPage } = useObjects(
    {
      schema: templateSchema,
      filters: search ? [{ name: "any__value", value: search }] : undefined,
      getAttributesVisible: (attributes) => attributes,
      getRelationshipsVisible: (relationships) => relationships,
      attributesOptions: { withMetadata: true },
      relationshipsOptions: { withMetadata: true },
    },
    // A create form starts from the values of the selected template.
    { staleTime: LIVE_QUERY_STALE_TIME_MS }
  );

  if (error) return <ErrorScreen message={error.message} />;

  const setSearchDebounced = debounce(setSearch, 300);

  return (
    <ComboboxList
      onValueChange={(newValue) => setSearchDebounced(newValue)}
      shouldFilter={false}
      {...props}
    >
      {isPending ? (
        <Spinner className="m-2 flex justify-center" />
      ) : (
        <>
          <ComboboxEmpty>No template found</ComboboxEmpty>

          {data.pages.map((page, _pageIndex) => {
            return page.map((node) => {
              return (
                <ComboboxItem key={node.id} value={node.id} onSelect={() => onSelect(node)}>
                  <span className="truncate">{getNodeLabel(node)}</span>
                </ComboboxItem>
              );
            });
          })}
        </>
      )}

      <ComboboxLoadMoreItem
        hasNextPage={hasNextPage}
        isFetchingNextPage={isFetchingNextPage}
        onLoadMore={fetchNextPage}
      />
    </ComboboxList>
  );
}
