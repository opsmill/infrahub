import { pluralize } from "@/shared/utils/string";

import type { SchemaChangeOperation } from "@/entities/schema-changes/domain/model/schema-change";
import {
  groupMergeOperations,
  isStepResultIncomplete,
} from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import { getDataEffect } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { OperationGroup } from "@/entities/schema-changes/ui/operation-group";
import {
  MergeOperationDetails,
  type MergeOperationLocation,
} from "@/entities/schema-changes/ui/operation-on-main";
import {
  getDataEffectText,
  MERGE_OUTCOME_FILL,
  MERGE_OUTCOME_TEXT,
} from "@/entities/schema-changes/ui/result-on-main.view";
import { formatEnumValue } from "@/entities/schema-changes/ui/schema-change.view";
import { OperationRowFrame } from "@/entities/schema-changes/ui/schema-change-operation-row";

export function MainChangeOperationGroups({
  openPosition,
  setOpenPosition,
  operations,
  location,
}: {
  openPosition: number | null | undefined;
  setOpenPosition: (position: number | null) => void;
  operations: SchemaChangeOperation[];
  location: MergeOperationLocation;
}) {
  const incomplete = isStepResultIncomplete(location.step);
  const groups = groupMergeOperations(location.step, operations);
  const firstFailure = groups.find((group) => group.outcome === "WOULD_FAIL")?.rows[0];
  const shownPosition =
    openPosition === undefined ? firstFailure?.operation.position : openPosition;

  return groups.map(({ outcome, rows }) => (
    <OperationGroup
      key={outcome}
      titleId={`schema-change-operations-${outcome}`}
      title={
        incomplete && outcome === "DATA_NOT_COUNTED"
          ? "Incomplete result"
          : formatEnumValue(outcome)
      }
      dot={MERGE_OUTCOME_FILL[outcome]}
      count={rows.length}
    >
      {rows.map(({ operation, result }) => {
        const migrations = result.migrations.map(({ migration }) => migration);
        const isOpen = shownPosition === operation.position;
        const effect =
          !incomplete && result.state === "PASSES"
            ? getDataEffectText(getDataEffect(migrations), migrations)
            : null;
        const summary =
          result.state === "NOT_CHECKED"
            ? "not checked"
            : result.state === "WOULD_FAIL"
              ? "would fail"
              : incomplete
                ? "incomplete result"
                : (effect ?? pluralize(migrations.length, "migration"));
        return (
          <OperationRowFrame
            key={operation.position}
            operation={operation}
            isOpen={isOpen}
            onToggle={() => setOpenPosition(isOpen ? null : operation.position)}
            migrationCount={
              effect || (!incomplete && result.state === "WOULD_FAIL") ? migrations.length : 0
            }
            outcome={
              <span
                className={
                  location.historical ? "text-foreground-muted" : MERGE_OUTCOME_TEXT[outcome]
                }
              >
                {location.historical && "Last check: "}
                {summary}
              </span>
            }
          >
            <MergeOperationDetails location={location} operation={operation} result={result} />
          </OperationRowFrame>
        );
      })}
    </OperationGroup>
  ));
}
