import { DiffBadge, DiffRow } from "@/shared/components/display/diff";

import type { SchemaChangeOperation } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getAddedElementSummary,
  getOperationChange,
  getOperationDiff,
  getOperationSectionWord,
} from "@/entities/schema-changes/domain/rules/schema-operation";

/** What the operation changes on one line, so the closed row already says it. */
export function SchemaChangeOperationDiffInline({
  operation,
}: {
  operation: SchemaChangeOperation;
}) {
  const change = getOperationChange(operation);

  switch (change.type) {
    case "added": {
      const summary = getAddedElementSummary(operation);
      return (
        <span className="text-xs wrap-anywhere text-success">
          {summary ? `Added: ${summary}` : "Added"}
        </span>
      );
    }
    case "removed":
      return <span className="text-xs text-danger">Removed</span>;
    case "updated":
      return (
        <span className="flex flex-wrap items-baseline gap-x-1 text-xs">
          <span className="wrap-anywhere text-foreground-muted">{change.property}:</span>
          <span className="wrap-anywhere text-foreground-muted line-through">{change.before}</span>
          <span aria-hidden="true">→</span>
          <span className="sr-only">becomes</span>
          <span className="font-medium wrap-anywhere text-info">{change.after}</span>
        </span>
      );
  }
}

/** The same rows as the schema and data diffs: the property, its value before and after. */
export function SchemaChangeOperationDiff({ operation }: { operation: SchemaChangeOperation }) {
  const diff = getOperationDiff(operation);
  const sectionWord = getOperationSectionWord(operation);

  return (
    <section aria-label="Schema diff" className="flex flex-col gap-2">
      <h4 className="text-sm font-medium">Schema diff</h4>
      <div className="overflow-hidden rounded-md border bg-content wrap-anywhere">
        <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2 text-sm">
          <DiffBadge status={diff.status} />
          <span className="font-semibold">{operation.kind}</span>
          {sectionWord && (
            <span className="text-foreground-muted">
              · {sectionWord}{" "}
              <span className="font-mono text-xs wrap-anywhere">{operation.element_name}</span>
            </span>
          )}
        </div>

        {diff.rows.length === 0 ? (
          <p className="px-3 py-2 text-sm text-foreground-muted">
            Removed. The definition before the removal is not recorded.
          </p>
        ) : (
          <>
            <div className="grid grid-cols-3 border-b pl-8 text-xs text-foreground-muted">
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
      </div>
    </section>
  );
}
