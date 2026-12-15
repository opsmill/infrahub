import { useEffect, useRef } from "react";

import { focusVisibleStyle } from "@/shared/components/ui/style";
import { useFormatDate } from "@/shared/context/date-preferences-context";
import { classNames } from "@/shared/utils/common";

import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getSchemaChangeDate,
  getSchemaChangeTitle,
  getSchemaChangeVersionLabel,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import { useRevisionOnMain } from "@/entities/schema-changes/ui/result-on-main";
import { RevisionOnMainText } from "@/entities/schema-changes/ui/revision-on-main-text";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";

interface SchemaChangeHistoryListProps {
  changes: SchemaChangeSummary[];
  selectedId: string;
  onSelect: (schemaChangeId: string) => void;
  /** How many schema changes the merge applies, when each row says its place in the merge; the oldest is first. */
  mergeCount?: number;
}

function RevisionOnMainLine({ change }: { change: SchemaChangeSummary }) {
  const onMain = useRevisionOnMain(change, useSchemaChangesBranchName());
  if (!onMain) return null;
  return (
    <RevisionOnMainText
      onMain={onMain}
      mainBranchName={onMain.mainBranchName}
      className="text-xs"
    />
  );
}

export function SchemaChangeHistoryList({
  changes,
  selectedId,
  onSelect,
  mergeCount,
}: SchemaChangeHistoryListProps) {
  const { formatDate } = useFormatDate();
  const selectedRef = useRef<HTMLButtonElement>(null);
  const isSelectedListed = changes.some((change) => change.id === selectedId);

  // The selection can change from outside the list, or reach a row of a page that loads later.
  useEffect(() => {
    if (isSelectedListed) selectedRef.current?.scrollIntoView({ block: "nearest" });
  }, [selectedId, isSelectedListed]);

  return (
    <ol className="flex flex-col gap-0.5 p-2">
      {changes.map((change, index) => {
        const isSelected = change.id === selectedId;
        return (
          <li key={change.id}>
            <button
              ref={isSelected ? selectedRef : undefined}
              type="button"
              aria-current={isSelected || undefined}
              onClick={() => onSelect(change.id)}
              className={classNames(
                focusVisibleStyle,
                "flex w-full items-baseline gap-x-2 rounded-md px-2 py-2 text-left text-sm transition-colors duration-150 ease-out hover:bg-content-strong",
                isSelected && "bg-selected hover:bg-selected"
              )}
            >
              <span className="w-14 shrink-0 font-mono text-xs tabular-nums">
                {getSchemaChangeVersionLabel(change)}
              </span>
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="line-clamp-2">{getSchemaChangeTitle(change)}</span>
                <time
                  dateTime={getSchemaChangeDate(change)}
                  className="whitespace-nowrap text-foreground-muted text-xs tabular-nums"
                >
                  {formatDate(getSchemaChangeDate(change), "datetime")}
                </time>
                {mergeCount !== undefined && (
                  <span className="text-foreground-muted text-xs tabular-nums">
                    {mergeCount - index} of {mergeCount} in the merge
                  </span>
                )}
                <RevisionOnMainLine change={change} />
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
