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
import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { NodeKindIcon } from "@/entities/nodes/object/ui/metadata/metadata-node-link";
import { useRelationships } from "@/entities/nodes/relationships/ui/queries/get-relationships.query";

// The id of the one tag that stands for all deleted nodes; node IDs are UUIDs, so it cannot clash.
const DELETED_TAG_ID = "deleted";

type LineageTagValue = NodeCore | { id: typeof DELETED_TAG_ID; count: number };

interface LineageChoices<TChoice extends string> {
  items: Array<{ id: TChoice; label: string }>;
  selected: TChoice | null;
  onSelect: (id: TChoice) => void;
}

interface LineageTagSelectProps<TChoice extends string> {
  label: string;
  peer: "LineageOwner" | "LineageSource";
  /** Singular, such as "owner". */
  noun: string;
  value: MetadataNodes;
  onChange: (value: MetadataNodes) => void;
  placeholder: React.ReactNode;
  /** Items listed above the nodes; picking one is reported apart from the nodes. */
  choices?: LineageChoices<TChoice>;
  autoFocus?: boolean;
}

/** A multiple select whose value is a row of removable tags: ✕ removes a tag without opening the list. */
export function LineageTagSelect<TChoice extends string>({
  label,
  peer,
  noun,
  value: nodes,
  onChange,
  placeholder,
  choices,
  autoFocus,
}: LineageTagSelectProps<TChoice>) {
  const groupRef = React.useRef<HTMLDivElement>(null);
  const buttonRef = React.useRef<HTMLButtonElement>(null);
  const [search, setSearch] = React.useState("");
  const setSearchDebounced = debounce(setSearch, 300);
  const { data, isPending, fetchNextPage, hasNextPage, isFetchingNextPage } = useRelationships({
    peer,
    search,
  });
  const candidates = data?.pages.flat() ?? [];
  const nodeIds = nodes.nodes.map(({ id }) => id);
  const selectedKeys = choices?.selected ? [choices.selected] : nodeIds;
  const tags: LineageTagValue[] = [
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
    // The tag list unmounts once empty, so focus would otherwise fall back to the page.
    if (keys.size >= tags.length) buttonRef.current?.focus();
  };

  return (
    <Select
      aria-label={label}
      selectionMode="multiple"
      value={selectedKeys}
      onChange={(keys) => change(keys.map(String))}
      className="min-w-0 max-w-full"
    >
      <Group
        ref={groupRef}
        className="flex min-w-0 max-w-full items-start gap-1 rounded-md border border-input-border bg-input py-0.5 pr-0.5 pl-1 shadow-input transition-colors duration-150 ease-out focus-within:border-ring data-hovered:border-border-strong"
      >
        {tags.length > 0 && (
          // Inside SelectValue, the tags stay out of the select's collection, so their keys cannot clash with its items.
          <SelectValue className="flex min-w-0 justify-end">
            {({ state }) => (
              <TagGroup
                aria-label={label}
                onRemove={remove}
                onAction={() => state.open()}
                className="min-w-0"
              >
                <TagList items={tags} className="flex min-w-0 flex-wrap justify-end gap-x-1">
                  {(tag) => <LineageTag tag={tag} noun={noun} />}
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

      <Popover placement="bottom end" triggerRef={groupRef} className="w-72">
        <Autocomplete onInputChange={setSearchDebounced}>
          <ListBox
            selectionMode="multiple"
            escapeKeyBehavior="none"
            className="max-h-80"
            emptyMessage={`No ${noun} found`}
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

function LineageTag({ tag, noun }: { tag: LineageTagValue; noun: string }) {
  const isDeleted = "count" in tag;
  const label = isDeleted ? pluralize(tag.count, `deleted ${noun}`) : getNodeLabel(tag);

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
              excludeFromTabOrder // Backspace and Delete remove the focused tag, so the button needs no Tab stop.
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
