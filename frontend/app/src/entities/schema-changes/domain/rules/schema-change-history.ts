import type { SchemaChangeMigrationCause } from "@/shared/api/graphql/generated/types";
import { pluralize } from "@/shared/utils/string";

import type {
  FailedSchemaLoad,
  SchemaChangeMigration,
  SchemaChangeSummary,
} from "@/entities/schema-changes/domain/model/schema-change";
import { getOperationTitle } from "@/entities/schema-changes/domain/rules/schema-operation";

/** The first operation in words and how many more the schema change holds, or its summary when it holds none. */
export function getSchemaChangeTitle(
  change: Pick<SchemaChangeSummary, "summary" | "operation_count" | "first_operation">
): string {
  if (!change.first_operation) return change.summary;

  const title = getOperationTitle(change.first_operation);
  const more = change.operation_count - 1;
  return more > 0 ? `${title}, and ${pluralize(more, "more operation")}` : title;
}

// The backend starts the name of an applied schema change with its version on five digits.
const SCHEMA_CHANGE_VERSION_DIGITS = 5;

export function formatSchemaChangeVersion(version: number): string {
  return String(version).padStart(SCHEMA_CHANGE_VERSION_DIGITS, "0");
}

/** The highest version among the applied schema changes, or null when none is applied. */
export function getLatestAppliedVersion(changes: Pick<SchemaChangeSummary, "version">[]) {
  const versions = changes.flatMap(({ version }) => (version === null ? [] : [version]));
  return versions.length > 0 ? Math.max(...versions) : null;
}

/** The version of an applied schema change, or its status in lower case when it has none. */
export function getSchemaChangeVersionLabel(
  change: Pick<SchemaChangeSummary, "version" | "status">
) {
  return change.version === null
    ? change.status.toLowerCase()
    : formatSchemaChangeVersion(change.version);
}

/** The time an applied schema change was written to the branch, or else the time it was created. */
export function getSchemaChangeDate(
  change: Pick<SchemaChangeSummary, "applied_at" | "created_at">
) {
  return change.applied_at ?? change.created_at;
}

export function getLatestSchemaChangeId(
  latest: SchemaChangeSummary | undefined,
  failed: FailedSchemaLoad | undefined
): string | null {
  if (!latest) return failed?.id ?? null;
  if (failed && Date.parse(failed.created_at) > Date.parse(getSchemaChangeDate(latest))) {
    return failed.id;
  }
  return latest.id;
}

export interface MigrationItem {
  migration: SchemaChangeMigration;
  cause?: SchemaChangeMigrationCause;
}

export interface MigrationGroup {
  migrationName: string;
  items: MigrationItem[];
}

/** Groups migrations by type, in the order each type first appears, because one type often repeats on many kinds. */
export function groupMigrationsByName(items: MigrationItem[]): MigrationGroup[] {
  const groups = new Map<string, MigrationItem[]>();
  for (const item of items) {
    const name = item.migration.migration_name;
    groups.set(name, [...(groups.get(name) ?? []), item]);
  }
  return [...groups].map(([migrationName, groupItems]) => ({ migrationName, items: groupItems }));
}

/** The kind, and the attribute or relationship and its property, that a migration acts on. */
export function getMigrationPath(
  migration: Pick<SchemaChangeMigration, "schema_kind" | "field_name" | "property_name">
): string {
  return [migration.schema_kind, migration.field_name, migration.property_name]
    .filter((part) => !!part)
    .join(".");
}

// A new revision between page reads can push the last row onto the next page.
export function getLoadedSchemaChanges<TChange extends Pick<SchemaChangeSummary, "id">>(
  pages: Array<{ items: TChange[] }>
): TChange[] {
  const seen = new Set<string>();
  return pages
    .flatMap((page) => page.items)
    .filter((change) => {
      if (seen.has(change.id)) return false;
      seen.add(change.id);
      return true;
    });
}

/** How the history and the buttons that move through it name a schema change: "00029 — Make height of Rack mandatory". */
export function getSchemaChangeLabel(
  change: Pick<
    SchemaChangeSummary,
    "version" | "status" | "summary" | "operation_count" | "first_operation"
  >
): string {
  return `${getSchemaChangeVersionLabel(change)} — ${getSchemaChangeTitle(change)}`;
}
