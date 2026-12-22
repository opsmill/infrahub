import { Autocomplete, ListBox, ListBoxLoadMoreItem, Popover, SelectItem } from "@infrahub/ui";
import { ChevronDownIcon, XIcon } from "lucide-react";
import React from "react";
import {
  Button,
  Collection,
  Group,
  type Key,
  ListBoxSection,
  Select,
  SelectValue,
  Tag,
  TagGroup,
  TagList,
} from "react-aria-components";

import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames, debounce } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import type { LineageMetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { NodeKindIcon } from "@/entities/nodes/object/ui/metadata/metadata-node-link";
import { useRelationships } from "@/entities/nodes/relationships/ui/queries/get-relationships.query";

const DELETED_TAG_ID = "deleted";
const DEFAULT_ROW_LABEL_WIDTH = "w-14";

type LineageMetadataSelectValue = NodeCore | { id: typeof DELETED_TAG_ID; count: number };

export interface LineageMetadataSelectChoices<TChoice extends string> {
  items: Array<{ id: TChoice; label: string }>;
  selected: TChoice | null;
  onSelect: (id: TChoice) => void;
}

export type LineageMetadataSelectVariant = "tags" | "row";

interface LineageMetadataSelectProps<TChoice extends string> {
  disabledReason?: string;
  variant?: LineageMetadataSelectVariant;
  label: string;
  peer: "LineageOwner" | "LineageSource";
  itemName: string;
  value: LineageMetadataNodes;
  onChange: (value: LineageMetadataNodes) => void;
  placeholder: React.ReactNode;
  choices?: LineageMetadataSelectChoices<TChoice>;
  excludeKinds?: string[];
  autoFocus?: boolean;
  rowLabelClassName?: string;
}

export function LineageMetadataSelect<TChoice extends string>(
  props: LineageMetadataSelectProps<TChoice>
) {
  if (!props.disabledReason) return <EditableLineageMetadataSelect {...props} />;
  return (
    <div className="flex items-start gap-2 px-1 py-1 text-foreground-muted text-xs">
      <span className={classNames("shrink-0", props.rowLabelClassName ?? DEFAULT_ROW_LABEL_WIDTH)}>
        {props.label}
      </span>
      <div className="wrap-anywhere min-w-0 flex-1">
        <LineageMetadataNodeNames
          nodes={props.value}
          itemName={props.itemName}
          placeholder={props.placeholder}
        />
        <p>{props.disabledReason}</p>
      </div>
    </div>
  );
}

function EditableLineageMetadataSelect<TChoice extends string>({
  variant = "tags",
  label,
  peer,
  itemName,
  value: nodes,
  onChange,
  placeholder,
  choices,
  excludeKinds = [],
  autoFocus,
  rowLabelClassName = DEFAULT_ROW_LABEL_WIDTH,
}: LineageMetadataSelectProps<TChoice>) {
  const groupRef = React.useRef<HTMLDivElement>(null);
  const buttonRef = React.useRef<HTMLButtonElement>(null);
  const [search, setSearch] = React.useState("");
  const setSearchDebounced = debounce(setSearch, 300);
  const { data, isPending, fetchNextPage, hasNextPage, isFetchingNextPage } = useRelationships({
    peer,
    search,
  });
  const candidates = (data?.pages.flat() ?? []).filter(
    (node) => !excludeKinds.includes(node.__typename)
  );
  const nodeIds = nodes.nodes.map(({ id }) => id);
  const selectedKeys = choices?.selected ? [choices.selected] : nodeIds;
  const tags: LineageMetadataSelectValue[] = [
    ...nodes.nodes,
    ...(nodes.deletedIds.length > 0
      ? [{ id: DELETED_TAG_ID, count: nodes.deletedIds.length } as const]
      : []),
  ];

  const change = (keys: string[]) => {
    const choice = choices?.items.find(({ id }) => keys.includes(id) && id !== choices.selected);
    if (choice) {
      choices?.onSelect(choice.id);
      return;
    }

    const known = [...nodes.nodes, ...candidates];
    onChange({
      nodes: keys
        .map((key) => known.find((node) => node.id === key))
        .filter((node) => node !== undefined),
      deletedIds: nodes.deletedIds,
    });
  };

  const remove = (keys: Set<Key>) => {
    onChange({
      nodes: nodes.nodes.filter(({ id }) => !keys.has(id)),
      deletedIds: keys.has(DELETED_TAG_ID) ? [] : nodes.deletedIds,
    });
    if (keys.size >= tags.length) buttonRef.current?.focus();
  };

  return (
    <Select
      aria-label={label}
      selectionMode="multiple"
      value={selectedKeys}
      onChange={(keys) => change(keys.map(String))}
      className={variant === "row" ? "w-full min-w-0" : "min-w-0 max-w-full"}
    >
      <LineageMetadataSelectTrigger
        variant={variant}
        label={label}
        itemName={itemName}
        nodes={nodes}
        tags={tags}
        placeholder={placeholder}
        autoFocus={autoFocus}
        rowLabelClassName={rowLabelClassName}
        groupRef={groupRef}
        buttonRef={buttonRef}
        onRemove={remove}
      />

      <Popover
        placement={variant === "row" ? "bottom start" : "bottom end"}
        triggerRef={variant === "row" ? buttonRef : groupRef}
        className="w-72"
      >
        <Autocomplete onInputChange={setSearchDebounced}>
          <ListBox
            selectionMode="multiple"
            escapeKeyBehavior="none"
            className="max-h-80"
            emptyMessage={`No ${itemName} found`}
          >
            {choices && (
              <ListBoxSection className="mb-1 border-border border-b pb-1">
                {choices.items.map((choice) => (
                  <SelectItem key={choice.id} id={choice.id} textValue={choice.label}>
                    {choice.label}
                  </SelectItem>
                ))}
              </ListBoxSection>
            )}
            <Collection items={candidates}>
              {(node) => (
                <SelectItem id={node.id} textValue={getNodeLabel(node)}>
                  <NodeKindIcon node={node} />
                  <span className="min-w-0 flex-1 break-words">{getNodeLabel(node)}</span>
                </SelectItem>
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
      </Popover>
    </Select>
  );
}

interface LineageMetadataSelectTriggerProps {
  variant: LineageMetadataSelectVariant;
  label: string;
  itemName: string;
  nodes: LineageMetadataNodes;
  tags: LineageMetadataSelectValue[];
  placeholder: React.ReactNode;
  autoFocus?: boolean;
  rowLabelClassName: string;
  groupRef: React.RefObject<HTMLDivElement | null>;
  buttonRef: React.RefObject<HTMLButtonElement | null>;
  onRemove: (keys: Set<Key>) => void;
}

function LineageMetadataSelectTrigger({
  variant,
  label,
  itemName,
  nodes,
  tags,
  placeholder,
  autoFocus,
  rowLabelClassName,
  groupRef,
  buttonRef,
  onRemove,
}: LineageMetadataSelectTriggerProps) {
  const namesId = React.useId();

  switch (variant) {
    case "row":
      return (
        <Button
          ref={buttonRef}
          autoFocus={autoFocus}
          aria-describedby={namesId}
          className={classNames(
            focusVisibleStyle,
            "flex w-full cursor-pointer items-start gap-2 rounded-md px-1 py-1 text-left text-xs outline-hidden transition-colors duration-150 ease-out aria-expanded:bg-border data-hovered:bg-border"
          )}
        >
          <span className={classNames("shrink-0 text-foreground-muted", rowLabelClassName)}>
            {label}
          </span>
          <span id={namesId} className="min-w-0 flex-1">
            <LineageMetadataNodeNames nodes={nodes} itemName={itemName} placeholder={placeholder} />
          </span>
          <ChevronDownIcon aria-hidden className="mt-px size-3.5 shrink-0 text-foreground-muted" />
        </Button>
      );
    case "tags":
      return (
        <Group
          ref={groupRef}
          className="flex min-w-0 max-w-full items-start gap-1 rounded-md border border-input-border bg-input py-0.5 pr-0.5 pl-1 shadow-input transition-colors duration-150 ease-out focus-within:border-ring data-hovered:border-border-strong"
        >
          {tags.length > 0 && (
            <SelectValue className="flex min-w-0 justify-end">
              {({ state }) => (
                <TagGroup
                  aria-label={label}
                  onRemove={onRemove}
                  onAction={() => state.open()}
                  className="min-w-0"
                >
                  <TagList items={tags} className="flex min-w-0 flex-wrap justify-end gap-x-1">
                    {(tag) => <LineageMetadataTag tag={tag} itemName={itemName} />}
                  </TagList>
                </TagGroup>
              )}
            </SelectValue>
          )}
          <Button
            ref={buttonRef}
            autoFocus={autoFocus}
            className={classNames(
              focusVisibleStyle,
              "flex shrink-0 cursor-pointer items-start gap-1 rounded text-foreground-muted outline-hidden transition-colors duration-150 ease-out aria-expanded:bg-border data-hovered:bg-border data-hovered:text-foreground",
              tags.length === 0
                ? "min-h-5 min-w-0 shrink py-0.5 pr-0.5 pl-1 text-right text-foreground"
                : "size-5 justify-center pt-0.75"
            )}
          >
            {tags.length === 0 && <span className="min-w-0">{placeholder}</span>}
            <ChevronDownIcon aria-hidden className="size-3.5 shrink-0 text-foreground-muted" />
          </Button>
        </Group>
      );
  }
}

interface LineageMetadataNodeNamesProps {
  nodes: LineageMetadataNodes;
  itemName: string;
  placeholder: React.ReactNode;
}

function LineageMetadataNodeNames({ nodes, itemName, placeholder }: LineageMetadataNodeNamesProps) {
  if (nodes.nodes.length === 0 && nodes.deletedIds.length === 0) {
    return <span className="text-foreground-muted">{placeholder}</span>;
  }

  return (
    <span className="flex flex-col items-start gap-1 text-foreground">
      {nodes.nodes.map((node) => (
        <span key={node.id} className="inline-flex max-w-full items-center gap-1">
          <NodeKindIcon node={node} />
          {getNodeLabel(node)}
        </span>
      ))}
      {nodes.deletedIds.length > 0 && (
        <span className="text-foreground-muted">
          {pluralize(nodes.deletedIds.length, `deleted ${itemName}`)}
        </span>
      )}
    </span>
  );
}

function LineageMetadataTag({
  tag,
  itemName,
}: {
  tag: LineageMetadataSelectValue;
  itemName: string;
}) {
  const isDeleted = "count" in tag;
  const label = isDeleted ? pluralize(tag.count, `deleted ${itemName}`) : getNodeLabel(tag);

  return (
    <Tag
      id={tag.id}
      textValue={label}
      className="group/tag flex h-5 min-w-0 cursor-pointer items-center gap-1 overflow-hidden whitespace-nowrap rounded pr-px pl-1 text-foreground outline-hidden transition-colors duration-150 ease-out hover:bg-border data-focus-visible:bg-border"
    >
      {({ allowsRemoving }) => (
        <>
          {!isDeleted && <NodeKindIcon node={tag} />}
          <span
            className={classNames("truncate", isDeleted && "text-foreground-muted")}
            title={label}
          >
            {label}
          </span>
          {allowsRemoving && (
            <Button
              slot="remove"
              excludeFromTabOrder
              className="flex size-4 shrink-0 cursor-pointer items-center justify-center rounded-sm text-foreground-muted opacity-0 transition-colors duration-150 ease-out group-hover/tag:opacity-100 data-hovered:bg-border-strong data-hovered:text-foreground group-data-focus-visible/tag:opacity-100"
            >
              <XIcon aria-hidden className="size-3" />
            </Button>
          )}
        </>
      )}
    </Tag>
  );
}
