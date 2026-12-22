import { Button } from "@infrahub/ui";
import type { PopoverTriggerProps } from "@radix-ui/react-popover";
import React from "react";

import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { Combobox, ComboboxContent } from "@/shared/components/ui/combobox";
import { PopoverTrigger } from "@/shared/components/ui/popover";
import { inputStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import type { NodeCore, NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { AddRelationshipAction } from "@/entities/nodes/relationships/ui/add-relationship-action";
import { RelationshipComboboxList } from "@/entities/nodes/relationships/ui/relationship-combobox-list";

export interface RelationshipManyInputProps
  extends Omit<PopoverTriggerProps, "value" | "onChange"> {
  className?: string;
  onChange: (value: Array<NodeCore>) => void;
  peer: string;
  value: Array<NodeCore> | null;
  filterQuery?: Record<string, string | number | boolean | string[]>;
  enforceFilterQueryOnIdSearch?: boolean;
  addNewInitialObject?: NodeFieldsWithMetadata;
  ref?: React.Ref<HTMLButtonElement>;
}

export function RelationshipManyInput({
  className,
  peer,
  value,
  onChange,
  filterQuery,
  enforceFilterQueryOnIdSearch,
  addNewInitialObject,
  ref,
  ...props
}: RelationshipManyInputProps) {
  const [open, setOpen] = React.useState(false);
  if (props.disabled) {
    return (
      <button {...props} type="button" ref={ref} className={classNames(inputStyle, className)}>
        {value?.map(getNodeLabel).join(", ")}
      </button>
    );
  }

  const handleSelect = (relationship: NodeCore) => {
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
                {getNodeLabel(node)}

                <Button
                  size="xs"
                  shape="circle"
                  variant="ghost"
                  preventFocusOnPress
                  onPress={() => {
                    onChange(value.filter((item) => item.id !== node.id));
                  }}
                  className="size-4 text-subtle-muted data-hovered:text-foreground"
                  aria-label="Remove"
                  data-testid="remove-option"
                >
                  &times;
                </Button>
              </Badge>
            ))}
          </div>

          <button
            ref={ref}
            type="button"
            className="h-3.5 w-3.5 text-subtle-muted outline-hidden"
            onClick={() => setOpen(!open)}
            {...props}
          >
            <Icon icon="mdi:unfold-more-horizontal" />
          </button>
        </div>
      </PopoverTrigger>

      <ComboboxContent
        // The list stays open between selections, so Escape must close it without also dismissing the drawer or dialog that holds the form.
        onEscapeKeyDown={(event) => event.stopPropagation()}
      >
        <RelationshipComboboxList
          peer={peer}
          onSelect={handleSelect}
          filterItem={(node) => !value?.some((v) => v.id === node.id)}
          filterQuery={filterQuery}
          enforceFilterQueryOnIdSearch={enforceFilterQueryOnIdSearch}
        />
        <AddRelationshipAction
          peer={peer}
          currentObject={addNewInitialObject}
          onSuccess={handleSelect}
        />
      </ComboboxContent>
    </Combobox>
  );
}
