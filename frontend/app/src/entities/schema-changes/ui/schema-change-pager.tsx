import { Button, Tooltip } from "@infrahub/ui";
import { useEffect, useEffectEvent, useRef } from "react";

import { Icon } from "@/shared/components/display/icon";
import { formatNumberDisplay } from "@/shared/utils/number";

import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import { getSchemaChangeLabel } from "@/entities/schema-changes/domain/rules/schema-change-history";

const NEWER_SCHEMA_CHANGE_KEY = "[";
const OLDER_SCHEMA_CHANGE_KEY = "]";

type Side = "newer" | "older";

const SIDE_WORD: Record<Side, string> = { newer: "Newer", older: "Older" };
const SIDE_ICON: Record<Side, string> = { newer: "mdi:arrow-up", older: "mdi:arrow-down" };
const SIDE_KEY: Record<Side, string> = {
  newer: NEWER_SCHEMA_CHANGE_KEY,
  older: OLDER_SCHEMA_CHANGE_KEY,
};

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return (
    target.isContentEditable ||
    target.closest("input, textarea, select, [role='dialog'], [role='alertdialog']") !== null
  );
}

/** Where a side leads: a schema change, the next page of the history, or nowhere and why. */
type SideTarget =
  | { kind: "change"; change: SchemaChangeSummary }
  | { kind: "next-page" }
  | { kind: "none"; reason: string };

function SideButton({
  side,
  target,
  isBusy,
  onMove,
}: {
  side: Side;
  target: SideTarget;
  isBusy: boolean;
  onMove: () => void;
}) {
  const word = SIDE_WORD[side];
  const key = SIDE_KEY[side];
  const description =
    target.kind === "change"
      ? getSchemaChangeLabel(target.change)
      : target.kind === "next-page"
        ? "Loads the next older schema changes"
        : target.reason;

  return (
    <Tooltip
      message={
        <span className="flex max-w-72 flex-col gap-0.5">
          <span>{description}</span>
          {target.kind !== "none" && (
            <span className="text-stone-300">
              Shortcut <kbd className="rounded border border-stone-500 px-1 font-mono">{key}</kbd>
            </span>
          )}
        </span>
      }
    >
      <Button
        variant="outline"
        size="sm"
        // A fixed width and a fixed label keep the other button and the position where they are after a move.
        className="w-24 justify-center"
        isDisabledAndFocusable={target.kind === "none" || isBusy}
        aria-label={`${word}: ${description}`}
        aria-keyshortcuts={key}
        onPress={onMove}
      >
        <Icon icon={SIDE_ICON[side]} aria-hidden="true" />
        {word}
      </Button>
    </Tooltip>
  );
}

interface SchemaChangePagerProps {
  branchName: string;
  /** The loaded schema changes of the history, newest first. */
  changes: SchemaChangeSummary[];
  selectedId: string;
  /** How many schema changes the history holds, on every page. */
  count: number;
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
  /** Loads the next page of the history and gives every schema change loaded then. */
  loadNextPage: () => Promise<SchemaChangeSummary[]>;
  onMove: (schemaChangeId: string) => void;
}

/** Moves to the newer or the older schema change of the history, with buttons or the [ and ] keys. */
export function SchemaChangePager({
  branchName,
  changes,
  selectedId,
  count,
  hasNextPage,
  isFetchingNextPage,
  loadNextPage,
  onMove,
}: SchemaChangePagerProps) {
  const navRef = useRef<HTMLElement>(null);
  const index = changes.findIndex((change) => change.id === selectedId);
  const isListed = index >= 0;
  const newer = isListed ? changes[index - 1] : undefined;
  const older = isListed ? changes[index + 1] : undefined;

  const notListedReason = "Loading the place of this schema change in the history";
  const newerTarget: SideTarget = newer
    ? { kind: "change", change: newer }
    : {
        kind: "none",
        reason: isListed ? `This is the newest schema change of ${branchName}.` : notListedReason,
      };
  const olderTarget: SideTarget = older
    ? { kind: "change", change: older }
    : isListed && hasNextPage
      ? { kind: "next-page" }
      : {
          kind: "none",
          reason: isListed ? `This is the oldest schema change of ${branchName}.` : notListedReason,
        };

  const moveTo = (schemaChangeId: string) => {
    // Keeps the buttons in view, so the reader lands on the title of the schema change below them.
    navRef.current?.scrollIntoView({ block: "nearest" });
    onMove(schemaChangeId);
  };

  const move = async (side: Side) => {
    const target = side === "newer" ? newerTarget : olderTarget;
    if (target.kind === "change") {
      moveTo(target.change.id);
    } else if (target.kind === "next-page" && !isFetchingNextPage) {
      const loaded = await loadNextPage();
      const loadedIndex = loaded.findIndex((change) => change.id === selectedId);
      const next = loadedIndex >= 0 ? loaded[loadedIndex + 1] : undefined;
      if (next) moveTo(next.id);
    }
  };

  const onKeyDown = useEffectEvent((event: KeyboardEvent) => {
    if (event.metaKey || event.ctrlKey || event.altKey || isTyping(event.target)) return;
    if (event.key === NEWER_SCHEMA_CHANGE_KEY) move("newer");
    else if (event.key === OLDER_SCHEMA_CHANGE_KEY) move("older");
    else return;
    event.preventDefault();
  });
  useEffect(() => {
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  return (
    <nav
      ref={navRef}
      aria-label="Newer and older schema changes"
      className="flex items-center gap-2"
    >
      <SideButton side="newer" target={newerTarget} isBusy={false} onMove={() => move("newer")} />
      <span className="min-w-24 text-center text-foreground-muted text-sm tabular-nums">
        {isListed ? formatNumberDisplay(index + 1) : "–"} of {formatNumberDisplay(count)}
      </span>
      <SideButton
        side="older"
        target={olderTarget}
        isBusy={olderTarget.kind === "next-page" && isFetchingNextPage}
        onMove={() => move("older")}
      />
    </nav>
  );
}
