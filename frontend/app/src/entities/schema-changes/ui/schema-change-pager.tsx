import { Tooltip } from "@infrahub/ui";
import React from "react";
import { Button as AriaButton } from "react-aria-components";

import { Icon } from "@/shared/components/display/icon";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import { getSchemaChangeLabel } from "@/entities/schema-changes/domain/rules/schema-change-history";

const NEWER_SCHEMA_CHANGE_KEY = "[";
const OLDER_SCHEMA_CHANGE_KEY = "]";

const POSITION_SEPARATOR = " / ";

type Side = "newer" | "older";

const SIDE_WORD: Record<Side, string> = { newer: "Newer", older: "Older" };
const SIDE_ICON: Record<Side, string> = { newer: "mdi:chevron-up", older: "mdi:chevron-down" };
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
  const key = SIDE_KEY[side];
  const description =
    target.kind === "change"
      ? getSchemaChangeLabel(target.change)
      : target.kind === "next-page"
        ? "Load older schema revisions"
        : target.reason;
  const label = `${SIDE_WORD[side]}: ${description}`;
  const isUnavailable = target.kind === "none" || isBusy;

  return (
    <Tooltip
      message={
        <span className="flex max-w-72 items-baseline gap-2">
          <span>{label}</span>
          {target.kind !== "none" && (
            <kbd className="shrink-0 rounded border border-stone-500 px-1 font-mono">{key}</kbd>
          )}
        </span>
      }
    >
      {/* Pending keeps the button focusable and hoverable, so its tooltip still says why it does nothing. */}
      <AriaButton
        aria-label={label}
        aria-keyshortcuts={key}
        isPending={isUnavailable}
        onPress={onMove}
        className={classNames(
          focusVisibleStyle,
          // As tall as the inside of the border; the pseudo-element makes a 40 by 40 target without reaching the other button.
          "relative flex size-6.5 items-center justify-center rounded-sm text-foreground transition-colors duration-150 ease-out before:absolute before:-inset-1.75",
          "data-hovered:bg-content-strong",
          "data-pending:cursor-default data-pending:bg-transparent data-pending:text-foreground-muted"
        )}
      >
        <Icon icon={SIDE_ICON[side]} aria-hidden="true" className="size-4" />
      </AriaButton>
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
  /** Whether the history never lists the selected schema change, however far it loads. */
  isSelectionUnlisted: boolean;
  loadNextPage: () => Promise<{ changes: SchemaChangeSummary[]; hasNextPage: boolean }>;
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
  isSelectionUnlisted,
  loadNextPage,
  onMove,
}: SchemaChangePagerProps) {
  const navRef = React.useRef<HTMLElement>(null);
  const index = changes.findIndex((change) => change.id === selectedId);
  const isListed = index >= 0;
  const newer = isListed ? changes[index - 1] : undefined;
  const older = isListed ? changes[index + 1] : undefined;

  const notListedReason = isSelectionUnlisted
    ? `This schema revision is not in the history of ${branchName}.`
    : "Finding this schema revision in the history";
  const newerTarget: SideTarget = newer
    ? { kind: "change", change: newer }
    : {
        kind: "none",
        reason: isListed ? `This is the newest schema revision of ${branchName}.` : notListedReason,
      };
  const olderTarget: SideTarget = older
    ? { kind: "change", change: older }
    : isListed && hasNextPage
      ? { kind: "next-page" }
      : {
          kind: "none",
          reason: isListed
            ? `This is the oldest schema revision of ${branchName}.`
            : notListedReason,
        };

  const moveTo = (schemaChangeId: string) => {
    // Keeps the buttons in view, so the reader lands on the title of the schema change beside them.
    navRef.current?.scrollIntoView({ block: "nearest" });
    onMove(schemaChangeId);
  };

  const move = async (side: Side) => {
    const target = side === "newer" ? newerTarget : olderTarget;
    if (target.kind === "change") {
      moveTo(target.change.id);
    } else if (target.kind === "next-page" && !isFetchingNextPage) {
      // A whole page can contain only attempts. Stop if the reader selects another row.
      while (navRef.current) {
        const loaded = await loadNextPage();
        const loadedIndex = loaded.changes.findIndex((change) => change.id === selectedId);
        if (!navRef.current || loadedIndex < 0) return;
        const next = loaded.changes[loadedIndex + 1];
        if (next) return moveTo(next.id);
        if (!loaded.hasNextPage) return;
      }
    }
  };

  const onKeyDown = React.useEffectEvent((event: KeyboardEvent) => {
    if (event.metaKey || event.ctrlKey || event.isComposing || isTyping(event.target)) return;
    if (event.key === NEWER_SCHEMA_CHANGE_KEY) move("newer");
    else if (event.key === OLDER_SCHEMA_CHANGE_KEY) move("older");
    else return;
    event.preventDefault();
  });
  React.useEffect(() => {
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  const countText = formatNumberDisplay(count);

  return (
    <nav
      ref={navRef}
      aria-label="Newer and older schema revisions"
      className="flex h-7 items-center rounded-md border"
    >
      <SideButton side="newer" target={newerTarget} isBusy={false} onMove={() => move("newer")} />
      <span
        className="px-1 text-center text-xs text-foreground-muted tabular-nums"
        // As wide as the largest position, so the position never moves the buttons.
        style={{ minWidth: `${2 * countText.length + POSITION_SEPARATOR.length}ch` }}
      >
        {isListed ? formatNumberDisplay(index + 1) : "–"}
        {POSITION_SEPARATOR}
        {countText}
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
