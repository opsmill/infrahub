import { useId, useState } from "react";

import { Icon } from "@/shared/components/display/icon";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { SchemaChangeOperationWithMigrationCount } from "@/entities/schema-changes/domain/model/schema-change";
import {
  formatOperationChange,
  getOperationChange,
  getOperationPath,
  getOperationTitle,
} from "@/entities/schema-changes/domain/rules/schema-operation";
import { SchemaChangeOperationDiff } from "@/entities/schema-changes/ui/schema-change-operation-diff";
import { SchemaChangeOperationMigrations } from "@/entities/schema-changes/ui/schema-change-operation-migrations";

interface SchemaChangeOperationRowProps {
  schemaChangeId: string;
  offsetHint: number;
  operation: SchemaChangeOperationWithMigrationCount;
}

export function SchemaChangeOperationRow({
  schemaChangeId,
  offsetHint,
  operation,
}: SchemaChangeOperationRowProps) {
  const [isOpen, setIsOpen] = useState(false);
  const panelId = useId();
  const path = getOperationPath(operation);
  const migrationCount = operation.migration_count;

  return (
    <li>
      <button
        type="button"
        aria-expanded={isOpen}
        aria-controls={panelId}
        onClick={() => setIsOpen(!isOpen)}
        className={classNames(
          focusVisibleStyle,
          "flex min-h-11 w-full items-start gap-3 px-3 py-2.5 text-left text-sm hover:bg-neutral-50"
        )}
      >
        <Icon
          icon={isOpen ? "mdi:chevron-down" : "mdi:chevron-right"}
          className="mt-0.5 size-4 shrink-0 text-foreground-muted"
        />
        <span className="flex min-w-0 grow flex-col gap-0.5">
          <span className="break-words">{getOperationTitle(operation)}</span>
          <span className="text-foreground-muted text-xs">
            <span className="font-mono">{path}</span>
            {" · "}
            {migrationCount > 0 ? pluralize(migrationCount, "migration") : "No migration"}
          </span>
          <span className="break-words text-foreground-muted text-xs">
            {formatOperationChange(getOperationChange(operation))}
          </span>
        </span>
      </button>

      {isOpen && (
        <div id={panelId} className="flex flex-col gap-4 border-t bg-neutral-50 px-3 py-4 sm:pl-10">
          <SchemaChangeOperationDiff operation={operation} />
          <div className="flex flex-col gap-2">
            <h4 className="font-medium text-sm">Migrations</h4>
            <SchemaChangeOperationMigrations
              schemaChangeId={schemaChangeId}
              offsetHint={offsetHint}
              position={operation.position}
              path={path}
            />
          </div>
        </div>
      )}
    </li>
  );
}
