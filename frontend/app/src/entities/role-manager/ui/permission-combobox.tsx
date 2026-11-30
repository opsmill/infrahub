import { Button, Spinner } from "@infrahub/ui";
import type { PopoverTriggerProps } from "@radix-ui/react-popover";
import React from "react";

import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { Badge } from "@/shared/components/ui/badge";
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxItem,
  ComboboxList,
  ComboboxLoadMoreItem,
} from "@/shared/components/ui/combobox";
import { PopoverTrigger } from "@/shared/components/ui/popover";
import { inputStyle } from "@/shared/components/ui/style";
import { classNames, debounce } from "@/shared/utils/common";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { useObjects } from "@/entities/nodes/object/ui/queries/get-objects.query";
import { AddRelationshipAction } from "@/entities/nodes/relationships/ui/add-relationship-action";
import { ACCOUNT_PERMISSION_OBJECT } from "@/entities/permission/domain/model/permission";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface PermissionNode extends NodeCore {
  identifier: { value: string };
}

export interface PermissionComboboxProps extends Omit<PopoverTriggerProps, "value" | "onChange"> {
  value: PermissionNode[] | null;
  onChange: (value: PermissionNode[]) => void;
}

// This component is a temporary solution to display the permissions in a combobox
// We cannot use relationship many because the general beheviour is to use hfid/display_label
// On permission, label is it an attribute called identifier
export function PermissionCombobox({
  value,
  onChange,
  className,
  ...props
}: PermissionComboboxProps) {
  const [open, setOpen] = React.useState(false);

  const handleSelect = (relationship: PermissionNode) => {
    onChange(value ? [...value, relationship] : [relationship]);
  };

  return (
    <Combobox open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <div
          className={classNames(
            inputStyle,
            "has-[>:last-child:focus]:border-ring has-[>:last-child:focus]:outline-hidden has-[>:last-child:focus]:ring-2 has-[>:last-child:focus]:ring-ring-halo",
            "cursor-pointer",
            className
          )}
        >
          <div className="flex grow flex-wrap gap-2">
            {value?.map((node) => (
              <Badge key={node.id} className="flex items-center gap-1 pr-0.5">
                {node.identifier?.value ?? node.display_label}

                <Button
                  size="xs"
                  shape="circle"
                  variant="ghost"
                  preventFocusOnPress
                  onPress={() => {
                    onChange(value.filter((item) => item.id !== node.id));
                  }}
                  className="h-4 w-4 text-subtle-muted data-hovered:text-foreground"
                  aria-label="Remove"
                  data-testid="remove-option"
                >
                  &times;
                </Button>
              </Badge>
            ))}
          </div>

          <button
            type="button"
            className="h-3.5 w-3.5 text-subtle-muted outline-hidden"
            onClick={() => setOpen(!open)}
            {...props}
          >
            <Icon icon="mdi:unfold-more-horizontal" />
          </button>
        </div>
      </PopoverTrigger>

      <ComboboxContent>
        <PermissionComboboxList onSelect={handleSelect} value={value} />
        <AddRelationshipAction peer={ACCOUNT_PERMISSION_OBJECT} onSuccess={handleSelect} />
      </ComboboxContent>
    </Combobox>
  );
}

export interface RelationshipComboboxListProps {
  ref?: React.Ref<HTMLDivElement>;
  value: PermissionNode[] | null;
  onSelect: (value: PermissionNode) => void;
}

export const PermissionComboboxList = ({ ref, value, onSelect }: RelationshipComboboxListProps) => {
  const [search, setSearch] = React.useState("");
  const { schema } = useSchema(ACCOUNT_PERMISSION_OBJECT);
  const { isPending, data, error, fetchNextPage, hasNextPage, isFetchingNextPage } = useObjects({
    schema: schema!,
    filters: search ? [{ name: "any__value", value: search }] : undefined,
  });

  if (error) return <ErrorScreen message={error.message} />;

  const setSearchDebounced = debounce(setSearch, 300);

  return (
    <ComboboxList
      ref={ref}
      onValueChange={(newValue) => setSearchDebounced(newValue)}
      shouldFilter={false}
    >
      {isPending ? (
        <Spinner className="m-2 flex justify-center" />
      ) : (
        <>
          <ComboboxEmpty>No {schema?.label ?? "results"} found</ComboboxEmpty>

          {data.pages.map((page) => {
            return page
              .filter((node) => !value?.some((v) => v.id === node.id))
              .map((n) => {
                const node = n as unknown as PermissionNode;
                return (
                  <ComboboxItem
                    key={node.id}
                    value={node.id}
                    selectedValue={null}
                    onSelect={() =>
                      onSelect({
                        id: node.id,
                        display_label: node.identifier.value,
                        identifier: { value: node.identifier.value },
                        __typename: node.__typename,
                      })
                    }
                  >
                    <span className="truncate">{node.identifier.value}</span>
                  </ComboboxItem>
                );
              });
          })}
        </>
      )}

<<<<<<< HEAD
      <ComboboxLoadMoreItem
        hasNextPage={hasNextPage}
        isFetchingNextPage={isFetchingNextPage}
        onLoadMore={fetchNextPage}
      />
=======
      {hasNextPage && (
        <ComboboxItem
          value="Load more"
          onSelect={() => fetchNextPage()}
          disabled={!hasNextPage || isFetchingNextPage}
          className="justify-center text-accent"
        >
          {isFetchingNextPage ? "Loading more..." : "Load more"}
        </ComboboxItem>
      )}
>>>>>>> origin/stable
    </ComboboxList>
  );
};
