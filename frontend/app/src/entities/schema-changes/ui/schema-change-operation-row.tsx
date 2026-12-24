import React from "react";

import { Icon } from "@/shared/components/display/icon";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type {
  SchemaChangeImpact,
  SchemaChangeOperation,
  SchemaChangeOperationWithMigrationCount,
} from "@/entities/schema-changes/domain/model/schema-change";
import type { OperationEffect } from "@/entities/schema-changes/domain/model/schema-operation-effect";
import type { OperationOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import {
  getOperationPath,
  getOperationTitle,
} from "@/entities/schema-changes/domain/rules/schema-operation";
import { hasCalculatedImpact } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import {
  MergeOperationDetails,
  type MergeOperationLocation,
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
import {
  findInvalidOperation,
  getEffectWords,
  getPlannedEffectWords,
} from "@/entities/schema-changes/ui/schema-change-operation-row.view";

const EFFECT_TEXT: Record<OperationEffect, string> = {
  FAILED: "text-danger",
  DELETED_DATA: "text-warning",
  CHANGED_DATA: "text-foreground-muted",
  NO_DATA_CHANGE: "text-foreground-muted",
  DATA_NOT_COUNTED: "text-foreground-muted",
  NO_MIGRATION: "text-foreground-muted",
};

interface OperationMigrationsProps {
  schemaChangeId: string;
  operation: SchemaChangeOperationWithMigrationCount;
}

function OperationMigrations({ schemaChangeId, operation }: OperationMigrationsProps) {
  const [page, setPage] = React.useState(1);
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
  onMain: OperationOnMain | null;
  onMainLocation: MergeOperationLocation | null;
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
  onMain,
  operation,
  effect,
  tense,
  impact,
  isOpen,
  onToggle,
}: SchemaChangeOperationRowProps) {
  const migrationCount = operation.migration_count;
  // The effect at the end of the row already counts the migrations, except a failure or a planned effect.
  const isMigrationCountApart = tense === "PLANNED" || effect === "FAILED";
  const onMainWords =
    onMain && onMainLocation ? getOperationOnMainText(onMain, onMainLocation.targetLabel) : null;
  const unknown = tense === "PLANNED" && !hasCalculatedImpact(impact);
  const isInvalid = tense === "PLANNED" && !!findInvalidOperation(operation, impact);

  return (
    <OperationRowFrame
      operation={operation}
      isOpen={isOpen}
      onToggle={onToggle}
      migrationCount={
        tense === "PLANNED"
          ? unknown
            ? 0
            : operation.planned_migration_counts.length
          : isMigrationCountApart
            ? migrationCount
            : 0
      }
      isInvalid={isInvalid}
      outcome={
        <>
          <span className={EFFECT_TEXT[effect]}>
            {tense === "PLANNED"
              ? getPlannedEffectWords(effect, operation, impact)
              : getEffectWords(effect, migrationCount)}
          </span>
          {onMainWords && (
            <span
              className={classNames(
                "text-xs",
                onMainLocation?.historical ? "text-foreground-muted" : onMainWords.className
              )}
            >
              {onMainLocation?.historical && "Last check: "}
              {onMainWords.text}
            </span>
          )}
        </>
      }
    >
      {unknown ? (
        <p className="text-foreground-muted text-sm">
          Planned migrations are unavailable for this operation.
        </p>
      ) : migrationCount === 0 ? (
        <p className="text-foreground-muted text-sm">No migration recorded for this operation.</p>
      ) : (
        <OperationMigrations schemaChangeId={schemaChangeId} operation={operation} />
      )}
      {onMain && onMainLocation && (
        <MergeOperationDetails location={onMainLocation} result={onMain} operation={operation} />
      )}
    </OperationRowFrame>
  );
}

interface OperationRowFrameProps {
  operation: SchemaChangeOperation;
  isOpen: boolean;
  onToggle: () => void;
  migrationCount: number;
  isInvalid?: boolean;
  outcome: React.ReactNode;
  children: React.ReactNode;
}

export function OperationRowFrame({
  operation,
  isOpen,
  onToggle,
  migrationCount,
  isInvalid,
  outcome,
  children,
}: OperationRowFrameProps) {
  const panelId = `schema-change-operation-${operation.position}`;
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
          "flex min-h-11 w-full scroll-mt-4 flex-wrap items-start gap-3 px-3 py-2.5 text-left text-sm transition-colors duration-150 ease-out hover:bg-content-muted"
        )}
      >
        <Icon
          icon={isOpen ? "mdi:chevron-down" : "mdi:chevron-right"}
          className="mt-0.5 size-4 shrink-0 text-foreground-muted"
          aria-hidden="true"
        />
        <span className="flex min-w-0 grow basis-40 flex-col gap-0.5">
          <span className="break-words">{getOperationTitle(operation)}</span>
          <span className="text-foreground-muted text-xs">
            <span className="wrap-anywhere font-mono">{getOperationPath(operation)}</span>
            {migrationCount > 0 && <> · {pluralize(migrationCount, "migration")}</>}
          </span>
          <SchemaChangeOperationDiffInline operation={operation} />
        </span>
        <span
          className={classNames(
            "wrap-anywhere ml-auto flex max-w-full flex-col items-end gap-0.5 text-right tabular-nums",
            // A reason is a sentence, so it wraps instead of squeezing the title of the operation.
            isInvalid ? "max-w-xs text-pretty" : "shrink-0"
          )}
        >
          {outcome}
        </span>
      </button>

      {isOpen && (
        <div
          id={panelId}
          className="flex flex-col gap-4 border-t bg-content-muted px-3 py-4 sm:pl-10"
        >
          <SchemaChangeOperationDiff operation={operation} />
          {children}
        </div>
      )}
    </li>
  );
}
