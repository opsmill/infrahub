import { useState } from "react";

import { Icon } from "@/shared/components/display/icon";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type {
  InvalidOperation,
  SchemaChangeImpact,
  SchemaChangeOperationWithMigrationCount,
} from "@/entities/schema-changes/domain/model/schema-change";
import type { OperationEffect } from "@/entities/schema-changes/domain/model/schema-operation-effect";
import type { DeletedUnit } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { getOperationOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import {
  getInvalidOperationReason,
  getOperationPath,
  getOperationTitle,
} from "@/entities/schema-changes/domain/rules/schema-operation";
import {
  countOperationFailingNodes,
  getDataEffect,
  getImpactValidations,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import {
  type OnMainLocation,
  OperationOnMainDetails,
} from "@/entities/schema-changes/ui/operation-on-main";
import { useGetSchemaChangeOperationMigrations } from "@/entities/schema-changes/ui/queries/get-schema-change-operation-migrations.query";
import { SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { getOperationOnMainText } from "@/entities/schema-changes/ui/result-on-main.view";
import {
  type EffectTense,
  getOperationRowId,
} from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeMigrationList } from "@/entities/schema-changes/ui/schema-change-migration-list";
import {
  SchemaChangeOperationDiff,
  SchemaChangeOperationDiffInline,
} from "@/entities/schema-changes/ui/schema-change-operation-diff";

const EFFECT_TEXT: Record<OperationEffect, string> = {
  FAILED: "text-danger",
  DELETED_DATA: "text-warning-strong",
  CHANGED_DATA: "text-foreground-muted",
  NO_MIGRATION: "text-foreground-muted",
};

const DELETED_UNITS: DeletedUnit[] = ["object", "value", "peer"];

function getEffectWords(effect: OperationEffect, migrationCount: number): string {
  if (effect === "FAILED") return "failed";
  return migrationCount > 0 ? pluralize(migrationCount, "migration") : "no migration";
}

function findInvalidOperation(
  operation: SchemaChangeOperationWithMigrationCount,
  impact: SchemaChangeImpact | null
): InvalidOperation | undefined {
  return impact?.invalid_operations.find(({ position }) => position === operation.position);
}

/** What an operation of a staged schema change would do, from the impact and its first page of planned migrations. */
function getPlannedEffectWords(
  effect: OperationEffect,
  operation: SchemaChangeOperationWithMigrationCount,
  impact: SchemaChangeImpact | null
): string {
  if (effect === "NO_MIGRATION") return "no migration";
  if (effect === "FAILED") {
    const invalid = findInvalidOperation(operation, impact);
    if (invalid) return `no longer fits: ${getInvalidOperationReason(operation, invalid)}`;
    const failing = impact
      ? countOperationFailingNodes(getImpactValidations(impact), operation.position)
      : 0;
    return failing > 0 ? `${pluralize(failing, "object")} would fail` : "would fail";
  }

  const { changedNodes, deleted } = getDataEffect(operation.migration_counts);
  if (effect === "DELETED_DATA") {
    const units = DELETED_UNITS.filter((unit) => deleted[unit] > 0);
    return units.length > 0
      ? `would delete ${units.map((unit) => pluralize(deleted[unit], unit)).join(" and ")}`
      : "would delete data";
  }
  return changedNodes > 0
    ? `would change ${pluralize(changedNodes, "object")}`
    : pluralize(operation.migration_count, "migration");
}

interface OperationMigrationsProps {
  schemaChangeId: string;
  operation: SchemaChangeOperationWithMigrationCount;
}

function OperationMigrations({ schemaChangeId, operation }: OperationMigrationsProps) {
  const [page, setPage] = useState(1);
  const query = useGetSchemaChangeOperationMigrations({
    schemaChangeId,
    position: operation.position,
    offset: getOffset(page, SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE),
  });

  return (
    <SchemaChangeMigrationList
      label={getOperationPath(operation)}
      count={operation.migration_count}
      page={page}
      onPageChange={setPage}
      query={query}
    />
  );
}

interface SchemaChangeOperationRowProps {
  schemaChangeId: string;
  /** The merge check of the revision, which says what the merge would do with the operation; null when the view shows none. */
  onMainLocation: OnMainLocation | null;
  operation: SchemaChangeOperationWithMigrationCount;
  effect: OperationEffect;
  tense: EffectTense;
  impact: SchemaChangeImpact | null;
  isOpen: boolean;
  onToggle: () => void;
}

export function SchemaChangeOperationRow({
  schemaChangeId,
  onMainLocation,
  operation,
  effect,
  tense,
  impact,
  isOpen,
  onToggle,
}: SchemaChangeOperationRowProps) {
  const panelId = `schema-change-operation-${operation.position}`;
  const migrationCount = operation.migration_count;
  // The effect at the end of the row already counts the migrations, except a failure or a planned effect.
  const isMigrationCountApart = tense === "PLANNED" || effect === "FAILED";
  const onMain = onMainLocation
    ? getOperationOnMain(onMainLocation.step, operation.position)
    : null;
  const onMainWords =
    onMain && onMainLocation ? getOperationOnMainText(onMain, onMainLocation.mainBranchName) : null;
  const isInvalid = tense === "PLANNED" && !!findInvalidOperation(operation, impact);

  return (
    <li>
      <button
        id={getOperationRowId(operation.position)}
        type="button"
        aria-expanded={isOpen}
        aria-controls={panelId}
        onClick={onToggle}
        className={classNames(
          focusVisibleStyle,
          "flex min-h-11 w-full scroll-mt-4 items-start gap-3 px-3 py-2.5 text-left text-sm transition-colors duration-150 ease-out hover:bg-content-muted"
        )}
      >
        <Icon
          icon={isOpen ? "mdi:chevron-down" : "mdi:chevron-right"}
          className="mt-0.5 size-4 shrink-0 text-foreground-muted"
          aria-hidden="true"
        />
        <span className="flex min-w-0 grow flex-col gap-0.5">
          <span className="break-words">{getOperationTitle(operation)}</span>
          <span className="text-foreground-muted text-xs">
            <span className="wrap-anywhere font-mono">{getOperationPath(operation)}</span>
            {isMigrationCountApart && migrationCount > 0 && (
              <> · {pluralize(migrationCount, "migration")}</>
            )}
          </span>
          <SchemaChangeOperationDiffInline operation={operation} />
        </span>
        <span
          className={classNames(
            "flex flex-col items-end gap-0.5 text-right tabular-nums",
            // A reason is a sentence, so it wraps instead of squeezing the title of the operation.
            isInvalid ? "max-w-xs text-pretty" : "shrink-0"
          )}
        >
          <span className={EFFECT_TEXT[effect]}>
            {tense === "PLANNED"
              ? getPlannedEffectWords(effect, operation, impact)
              : getEffectWords(effect, migrationCount)}
          </span>
          {onMainWords && (
            <span className={classNames("text-xs", onMainWords.className)}>{onMainWords.text}</span>
          )}
        </span>
      </button>

      {isOpen && (
        <div
          id={panelId}
          className="flex flex-col gap-4 border-t bg-content-muted px-3 py-4 sm:pl-10"
        >
          <SchemaChangeOperationDiff operation={operation} />
          {migrationCount === 0 ? (
            <p className="text-foreground-muted text-sm">
              No migration: this operation changes the schema only, and the data stays as it is.
            </p>
          ) : (
            <OperationMigrations schemaChangeId={schemaChangeId} operation={operation} />
          )}
          {onMain && onMainLocation && (
            <OperationOnMainDetails
              location={onMainLocation}
              onMain={onMain}
              operation={operation}
            />
          )}
        </div>
      )}
    </li>
  );
}
