import { useState } from "react";

import { Icon } from "@/shared/components/display/icon";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type { SchemaChangeOperationWithMigrationCount } from "@/entities/schema-changes/domain/model/schema-change";
import type { OperationEffect } from "@/entities/schema-changes/domain/model/schema-operation-effect";
import {
  getOperationPath,
  getOperationTitle,
} from "@/entities/schema-changes/domain/rules/schema-operation";
import { useGetSchemaChangeOperationMigrations } from "@/entities/schema-changes/ui/queries/get-schema-change-operation-migrations.query";
import { SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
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

function getEffectWords(effect: OperationEffect, migrationCount: number): string {
  if (effect === "FAILED") return "failed";
  return migrationCount > 0 ? pluralize(migrationCount, "migration") : "no migration";
}

interface OperationMigrationsProps {
  schemaChangeId: string;
  offsetHint: number;
  operation: SchemaChangeOperationWithMigrationCount;
}

function OperationMigrations({ schemaChangeId, offsetHint, operation }: OperationMigrationsProps) {
  const [page, setPage] = useState(1);
  const query = useGetSchemaChangeOperationMigrations({
    schemaChangeId,
    offsetHint,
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
  offsetHint: number;
  operation: SchemaChangeOperationWithMigrationCount;
  effect: OperationEffect;
  isOpen: boolean;
  onToggle: () => void;
}

export function SchemaChangeOperationRow({
  schemaChangeId,
  offsetHint,
  operation,
  effect,
  isOpen,
  onToggle,
}: SchemaChangeOperationRowProps) {
  const panelId = `schema-change-operation-${operation.position}`;
  const migrationCount = operation.migration_count;

  return (
    <li>
      <button
        type="button"
        aria-expanded={isOpen}
        aria-controls={panelId}
        onClick={onToggle}
        className={classNames(
          focusVisibleStyle,
          "flex min-h-11 w-full items-start gap-3 px-3 py-2.5 text-left text-sm hover:bg-neutral-50"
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
            <span className="break-all font-mono">{getOperationPath(operation)}</span>
            {migrationCount > 0 && <> · {pluralize(migrationCount, "migration")}</>}
          </span>
          <SchemaChangeOperationDiffInline operation={operation} />
        </span>
        <span className={classNames("shrink-0 text-right tabular-nums", EFFECT_TEXT[effect])}>
          {getEffectWords(effect, migrationCount)}
        </span>
      </button>

      {isOpen && (
        <div id={panelId} className="flex flex-col gap-4 border-t bg-neutral-50 px-3 py-4 sm:pl-10">
          <SchemaChangeOperationDiff operation={operation} />
          {migrationCount === 0 ? (
            <p className="text-foreground-muted text-sm">
              No migration: this operation changes the schema only, and the data stays as it is.
            </p>
          ) : (
            <OperationMigrations
              schemaChangeId={schemaChangeId}
              offsetHint={offsetHint}
              operation={operation}
            />
          )}
        </div>
      )}
    </li>
  );
}
