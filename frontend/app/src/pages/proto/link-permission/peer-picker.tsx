import { Button, Spinner, Tooltip } from "@infrahub/ui";
import { Command as CommandPrimitive } from "cmdk";
import { CheckIcon, LockIcon } from "lucide-react";
import React from "react";

import { Combobox, ComboboxContent, ComboboxTrigger } from "@/shared/components/ui/combobox";
import { Command, CommandInput, CommandItem, CommandList } from "@/shared/components/ui/command";
import { inputErrorStyle, inputStyle } from "@/shared/components/ui/style";
import { useDebounce } from "@/shared/hooks/useDebounce";
import { classNames } from "@/shared/utils/common";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useRelationships } from "@/entities/nodes/relationships/ui/queries/get-relationships.query";

import type { Peer } from "./decisions";

export interface PeerPickerProps {
  peer: string;
  value: Peer | null;
  onChange: (value: Peer | null) => void;
  /** The backend's message refusing `next`, or null when the change is allowed. */
  refusalOf: (next: Peer | null) => string | null;
  isInvalid?: boolean;
}

function usePeerList(peer: string, open: boolean) {
  const [search, setSearch] = React.useState("");
  const searchQuery = useDebounce(search, 500);
  const query = useRelationships({ peer, search: searchQuery }, { enabled: open });
  const results = (query.data?.pages.flat() ?? []) as Peer[];
  return { ...query, results, setSearch };
}

function PeerLabel({ peer, isMuted }: { peer: Peer; isMuted?: boolean }) {
  return (
    <span className={classNames("min-w-0 truncate", isMuted && "text-subtle-muted")}>
      {getNodeLabel(peer as NodeCore)}
    </span>
  );
}

function PeerTrigger({
  value,
  isLoading,
  isInvalid,
}: {
  value: Peer | null;
  isLoading?: boolean;
  isInvalid?: boolean;
}) {
  return (
    <ComboboxTrigger
      aria-invalid={isInvalid || undefined}
      className={classNames(inputStyle, "cursor-pointer gap-2", isInvalid && inputErrorStyle)}
    >
      {value ? (
        <PeerLabel peer={value} />
      ) : (
        <span className="text-subtle-muted">Select an object</span>
      )}
      {isLoading && <Spinner className="ml-auto" />}
    </ComboboxTrigger>
  );
}

function LoadMore({ list }: { list: ReturnType<typeof usePeerList> }) {
  if (!list.hasNextPage) return null;
  return (
    <div className="pt-2">
      <Button
        variant="ghost"
        className="w-full border-custom-blue-500/10 font-normal text-custom-blue-700 not-data-disabled:data-hovered:bg-custom-blue-500/10"
        onPress={() => list.fetchNextPage()}
        isDisabled={list.isFetchingNextPage}
      >
        {list.isFetchingNextPage ? "Loading more..." : "Load more"}
      </Button>
    </div>
  );
}

/** Lists every peer; a refused one is locked and gives the backend's reason in a row tooltip. */
export function PeerPicker({ peer, value, onChange, refusalOf, isInvalid }: PeerPickerProps) {
  const [open, setOpen] = React.useState(false);
  const [active, setActive] = React.useState("");
  const list = usePeerList(peer, open);

  const rows = list.results.map((node) => ({
    node,
    reason: node.id === value?.id ? null : refusalOf(node),
  }));
  const activeRow = rows.find(({ node }) => node.id === active);
  const tooltipId = useWarmTooltip(activeRow?.reason ? activeRow.node.id : null);

  return (
    <Combobox open={open} onOpenChange={setOpen}>
      <PeerTrigger value={value} isLoading={list.isFetching} isInvalid={isInvalid} />
      <ComboboxContent>
        <Command shouldFilter={false} value={active} onValueChange={setActive}>
          <CommandInput placeholder="Filter..." onValueChange={list.setSearch} />
          <CommandList>
            {!list.isFetching && !list.error && (
              <CommandPrimitive.Empty className="p-2 text-center text-sm">
                No results found
              </CommandPrimitive.Empty>
            )}
            {rows.map(({ node, reason }) => (
              <PeerRow
                key={node.id}
                node={node}
                reason={reason}
                isSelected={node.id === value?.id}
                isTooltipOpen={tooltipId === node.id}
                onSelect={() => {
                  if (reason) return;
                  onChange(node.id === value?.id ? null : node);
                  setOpen(false);
                }}
              />
            ))}
            {list.isFetching && <Spinner className="m-2 flex justify-center" />}
            <LoadMore list={list} />
          </CommandList>
        </Command>
      </ComboboxContent>
    </Combobox>
  );
}

function PeerRow({
  node,
  reason,
  isSelected,
  isTooltipOpen,
  onSelect,
}: {
  node: Peer;
  reason: string | null;
  isSelected: boolean;
  isTooltipOpen: boolean;
  onSelect: () => void;
}) {
  const row = (
    <CommandItem
      value={node.id}
      aria-description={reason ?? undefined}
      className={classNames(
        reason &&
          "cursor-not-allowed data-[selected=true]:bg-border data-[selected=true]:text-foreground"
      )}
      onSelect={onSelect}
    >
      <RowSlot isSelected={isSelected} isRefused={!!reason} />
      <PeerLabel peer={node} isMuted={!!reason} />
    </CommandItem>
  );

  if (!reason) return row;

  return (
    <Tooltip
      message={reason}
      isOpen={isTooltipOpen}
      placement="start"
      nonInteractiveTrigger
      className="max-w-64"
    >
      {row}
    </Tooltip>
  );
}

function RowSlot({ isSelected, isRefused }: { isSelected: boolean; isRefused: boolean }) {
  if (isSelected) return <CheckIcon aria-hidden="true" className="size-3.5 shrink-0 text-accent" />;
  if (isRefused) {
    return <LockIcon aria-hidden="true" className="size-3.5 shrink-0 text-subtle-muted" />;
  }
  return <span aria-hidden="true" className="size-3.5 shrink-0" />;
}

/**
 * The first tooltip waits for the pointer to settle; moving to the next refused row while one is
 * open shows the next one at once, as neighbouring tooltips do.
 */
function useWarmTooltip(activeRefusedId: string | null) {
  const [shown, setShown] = React.useState<string | null>(null);
  const isWarm = React.useRef(false);

  React.useEffect(() => {
    if (!activeRefusedId) {
      setShown(null);
      const cool = window.setTimeout(() => {
        isWarm.current = false;
      }, 300);
      return () => window.clearTimeout(cool);
    }
    if (isWarm.current) {
      setShown(activeRefusedId);
      return;
    }
    const open = window.setTimeout(() => {
      isWarm.current = true;
      setShown(activeRefusedId);
    }, 300);
    return () => window.clearTimeout(open);
  }, [activeRefusedId]);

  return shown;
}
