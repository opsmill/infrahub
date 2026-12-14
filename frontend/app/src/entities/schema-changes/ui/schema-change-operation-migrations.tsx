import { useState } from "react";

import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { TablePagination } from "@/shared/components/table/table-pagination";
import { getOffset } from "@/shared/utils/table-pagination";

import { useGetSchemaChangeOperationMigrations } from "@/entities/schema-changes/ui/queries/get-schema-change-operation-migrations.query";
import { SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { SchemaChangeMigrationGroups } from "@/entities/schema-changes/ui/schema-change-migration-groups";

interface SchemaChangeOperationMigrationsProps {
  schemaChangeId: string;
  offsetHint: number;
  position: number;
  path: string;
}

export function SchemaChangeOperationMigrations({
  schemaChangeId,
  offsetHint,
  position,
  path,
}: SchemaChangeOperationMigrationsProps) {
  const [page, setPage] = useState(1);
  const { data, error, isPending } = useGetSchemaChangeOperationMigrations({
    schemaChangeId,
    offsetHint,
    position,
    offset: getOffset(page, SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE),
  });

  if (isPending) {
    return <LoadingIndicator message="Loading migrations..." className="justify-start" />;
  }

  if (error) {
    return <p className="text-danger text-sm">Could not load the migrations: {error.message}</p>;
  }

  if (data.count === 0) {
    return (
      <p className="text-foreground-muted text-sm">
        No migration: this operation changes the schema only.
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <SchemaChangeMigrationGroups items={data.items} />
      {data.count > SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE && (
        <TablePagination
          aria-label={`Pages of the migrations of ${path}`}
          page={page}
          pageSize={SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE}
          totalCount={data.count}
          onPageChange={setPage}
        />
      )}
    </div>
  );
}
