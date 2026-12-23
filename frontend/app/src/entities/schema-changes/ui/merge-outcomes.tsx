import { Tooltip } from "@infrahub/ui";
import { Button as AriaButton } from "react-aria-components";

import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type {
  MergeOutcomeCount,
  SideOperations,
} from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import { useOperationTarget } from "@/entities/schema-changes/ui/operation-target";
import { Count } from "@/entities/schema-changes/ui/schema-change-summary-parts";

import {
  getSectionDetail,
  getSectionName,
  MERGE_OUTCOME_FILL,
  MERGE_OUTCOME_LABEL,
} from "./result-on-main.view";

export function OperationCounts({
  operations,
  title,
}: {
  operations: SideOperations;
  title: string;
}) {
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const { setTarget } = useOperationTarget();
  const select = ({ firstOperation }: MergeOutcomeCount) => {
    if (!firstOperation) return;
    const { step, position } = firstOperation;
    const schemaChangeId = step.schema_change?.id;
    if (!schemaChangeId) return;
    setTarget({ schemaChangeId, position });
    setSelectedId(schemaChangeId);
  };

  return (
    <ul
      aria-label={`${title}, operations by effect`}
      className="flex flex-wrap gap-x-2 gap-y-1 text-xs"
    >
      {operations.counts.map((count) => {
        if (!count.operationCount) return null;
        return (
          <li key={count.outcome}>
            <Tooltip message={getSectionDetail(count)}>
              <AriaButton
                aria-label={getSectionName(count)}
                isDisabled={!count.firstOperation?.step.schema_change}
                onPress={() => select(count)}
                className={classNames(
                  "inline-flex items-center gap-1 rounded hover:underline",
                  focusVisibleStyle
                )}
              >
                <span
                  aria-hidden="true"
                  className={classNames("size-1.5 rounded-full", MERGE_OUTCOME_FILL[count.outcome])}
                />
                <span>
                  <span className="font-semibold tabular-nums">
                    {formatNumberDisplay(count.operationCount)}
                  </span>{" "}
                  {MERGE_OUTCOME_LABEL[count.outcome]}
                </span>
              </AriaButton>
            </Tooltip>
          </li>
        );
      })}
    </ul>
  );
}

export function MergeTotals({
  changes,
  operations,
  migrations,
  partial = false,
  incomplete = false,
}: {
  changes: number;
  operations: number;
  migrations: number;
  partial?: boolean;
  incomplete?: boolean;
}) {
  return (
    <p className="text-foreground-muted text-sm">
      {partial && "At least "}
      <Count count={changes} word="schema revision" />
      {" → "}
      {incomplete && !operations ? (
        <span>Operation counts unavailable</span>
      ) : (
        <>
          {(partial || incomplete) && "at least "}
          <Count count={operations} word="operation" />
        </>
      )}
      {" → "}
      {partial && "at least "}
      <Count count={migrations} word="migration" />
    </p>
  );
}
