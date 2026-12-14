import { useState } from "react";

import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { TablePagination } from "@/shared/components/table/table-pagination";
import { getOffset } from "@/shared/utils/table-pagination";

import { useGetSchemaChangeOperations } from "@/entities/schema-changes/ui/queries/get-schema-change-operations.query";
import { SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { SchemaChangeOperationRow } from "@/entities/schema-changes/ui/schema-change-operation-row";

interface SchemaChangeOperationsProps {
  schemaChangeId: string;
  offsetHint: number;
}

export function SchemaChangeOperations({
  schemaChangeId,
  offsetHint,
}: SchemaChangeOperationsProps) {
  const [page, setPage] = useState(1);
  const { data, error, isPending } = useGetSchemaChangeOperations({
    schemaChangeId,
    offsetHint,
    offset: getOffset(page, SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE),
  });

  return (
    <section aria-labelledby="schema-change-operations-title" className="flex flex-col gap-3">
      <h3 id="schema-change-operations-title" className="font-semibold text-base">
        Operations
        {data && (
          <span className="ml-2 text-foreground-muted tabular-nums">{data.value.count}</span>
        )}
      </h3>

      {isPending && <LoadingIndicator message="Loading operations..." className="justify-start" />}

      {error && (
        <p className="text-danger text-sm">Could not load the operations: {error.message}</p>
      )}

      {data && (
        <>
          <ul className="flex flex-col divide-y overflow-hidden rounded-lg border bg-content">
            {data.value.items.map((operation) => (
              <SchemaChangeOperationRow
                key={operation.position}
                schemaChangeId={schemaChangeId}
                offsetHint={data.offset}
                operation={operation}
              />
            ))}
          </ul>
          {data.value.count > SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE && (
            <TablePagination
              aria-label="Pages of operations"
              page={page}
              pageSize={SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE}
              totalCount={data.value.count}
              onPageChange={setPage}
            />
          )}
        </>
      )}
    </section>
  );
}
