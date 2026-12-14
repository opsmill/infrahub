import { DiffBadge, DiffRow } from "@/entities/diff/ui/node-diff/utils";
import type { SchemaChangeOperation } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getOperationDiff,
  getOperationPath,
} from "@/entities/schema-changes/domain/rules/schema-operation";

export function SchemaChangeOperationDiff({ operation }: { operation: SchemaChangeOperation }) {
  const diff = getOperationDiff(operation);

  return (
    <section aria-label="Schema diff" className="overflow-hidden rounded-md border bg-content">
      <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2 text-sm">
        <DiffBadge status={diff.status} />
        <span className="font-mono text-xs">{getOperationPath(operation)}</span>
      </div>

      {diff.rows.length === 0 ? (
        <p className="px-3 py-2 text-foreground-muted text-sm">
          Removed. The definition before the removal is not recorded.
        </p>
      ) : (
        <>
          <div className="grid grid-cols-3 border-b pl-8 text-foreground-muted text-xs">
            <span className="py-1.5">Property</span>
            <span className="p-1.5">Before</span>
            <span className="p-1.5">After</span>
          </div>
          {diff.rows.map((row) => (
            <DiffRow
              key={row.property}
              status={diff.status}
              title={<div className="flex items-center py-2 font-semibold">{row.property}</div>}
              left={row.before}
              right={row.after}
            />
          ))}
        </>
      )}
    </section>
  );
}
