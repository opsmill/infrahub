import { SchemaChangeMigrationCause } from "@/shared/api/graphql/generated/types";
import { Badge } from "@/shared/components/ui/badge";

import {
  getMigrationPath,
  groupMigrationsByName,
  type MigrationItem,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import { formatEnumValue } from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeStatusBadge } from "@/entities/schema-changes/ui/schema-change-status-badge";

function CauseBadge({ cause }: { cause: SchemaChangeMigrationCause }) {
  return (
    <Badge
      variant={cause === SchemaChangeMigrationCause.STATED ? "gray-outline" : "lightgray-outline"}
    >
      {formatEnumValue(cause)}
    </Badge>
  );
}

/** A page of migrations, grouped by type because one type often repeats on many kinds. */
export function SchemaChangeMigrationGroups({ items }: { items: MigrationItem[] }) {
  return (
    <div className="flex flex-col gap-3">
      {groupMigrationsByName(items).map((group) => (
        <div key={group.migrationName} className="flex flex-col gap-1.5">
          <h5 className="font-medium font-mono text-xs">{group.migrationName}</h5>
          <div className="overflow-x-auto rounded-md border bg-content">
            <table className="w-full text-left text-sm">
              <thead className="sr-only">
                <tr>
                  <th scope="col">Schema path</th>
                  <th scope="col">Cause</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {group.items.map(({ migration, cause }) => (
                  <tr key={migration.id}>
                    <td className="px-3 py-1.5">
                      <span className="font-mono text-xs">{getMigrationPath(migration)}</span>
                      {migration.errors.map((error) => (
                        <p key={error} className="text-danger text-xs">
                          {error}
                        </p>
                      ))}
                    </td>
                    <td className="w-0 px-3 py-1.5">{cause && <CauseBadge cause={cause} />}</td>
                    <td className="w-0 whitespace-nowrap px-3 py-1.5 text-right">
                      <SchemaChangeStatusBadge status={migration.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
}
