import { Button } from "@infrahub/ui";

import {
  SchemaChangeMigrationCause,
  SchemaChangeMigrationCountUnknownReason,
  SchemaChangeMigrationStatus,
} from "@/shared/api/graphql/generated/types";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";
import { pluralize } from "@/shared/utils/string";
import { getPageWindow, getTotalPages } from "@/shared/utils/table-pagination";

import type {
  Page,
  SchemaChangeMigration,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  getMigrationPath,
  groupMigrationsByName,
  type MigrationItem,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import { getDeletedUnit } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { getMigrationLabel } from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SchemaChangeStatusText } from "@/entities/schema-changes/ui/schema-change-status-text";

export function CauseTag({ cause }: { cause: SchemaChangeMigrationCause }) {
  const isDerived = cause === SchemaChangeMigrationCause.DERIVED;
  return (
    <span
      className={classNames(
        "inline-flex rounded border border-border-strong px-1.5 text-xs leading-5",
        isDerived ? "border-dashed text-foreground-muted" : "text-foreground"
      )}
    >
      {isDerived ? "Derived" : "Stated"}
    </span>
  );
}

const COUNT_UNKNOWN_REASON: Record<SchemaChangeMigrationCountUnknownReason, string> = {
  [SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED]:
    "Not counted: an earlier migration renames an attribute that it selects.",
  [SchemaChangeMigrationCountUnknownReason.INHERITANCE_CHANGED]:
    "Not counted: an earlier migration changes the generics that its kinds inherit from.",
  [SchemaChangeMigrationCountUnknownReason.KIND_REMOVED]:
    "Not counted: an earlier migration removes a kind that it selects.",
  [SchemaChangeMigrationCountUnknownReason.KIND_RENAMED]:
    "Not counted: an earlier migration renames a kind that it selects.",
};

/** What a planned migration would do on each kind, as the impact counted it. */
function PlannedCounts({ migration }: { migration: SchemaChangeMigration }) {
  if (migration.status !== SchemaChangeMigrationStatus.PLANNED) return null;

  const { kind_counts: kindCounts, kind_counts_unknown_reason: unknownReason } = migration;
  const unit = getDeletedUnit(migration.migration_name);
  const text =
    kindCounts === null
      ? unknownReason
        ? COUNT_UNKNOWN_REASON[unknownReason]
        : "Not counted."
      : kindCounts.length === 0
        ? "would change no object"
        : kindCounts
            .map(({ kind, node_count: objects, deleted_count: deleted }) =>
              deleted > 0
                ? `would delete ${pluralize(deleted, unit)} on ${pluralize(objects, "object")} of ${kind}`
                : `would change ${pluralize(objects, "object")} of ${kind}`
            )
            .join(", ");

  return <p className="text-foreground-muted text-xs">{text}</p>;
}

function MigrationGroup({
  migrationName,
  items,
  isPartOfAPage,
}: {
  migrationName: string;
  items: MigrationItem[];
  isPartOfAPage: boolean;
}) {
  const derived = items.filter(({ cause }) => cause === SchemaChangeMigrationCause.DERIVED).length;
  // A tag on every row says nothing when they all share a cause; the heading says it once.
  const isCauseMixed = derived > 0 && derived < items.length;
  const causes = derived === 0 ? "" : isCauseMixed ? `, ${derived} derived` : ", all derived";

  return (
    <div className="flex flex-col gap-1.5">
      <h5 className="flex flex-wrap items-baseline gap-x-2 text-sm">
        <span className="font-medium">{getMigrationLabel(migrationName)}</span>
        {!isPartOfAPage && (
          <span className="text-foreground-muted tabular-nums">
            {pluralize(items.length, "migration")}
            {causes}
          </span>
        )}
      </h5>
      <div className="overflow-x-auto rounded-md border bg-content">
        <table className="w-full text-left text-sm">
          <thead className="sr-only">
            <tr>
              <th scope="col">Kind and field</th>
              <th scope="col">How the operation reaches it</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {items.map(({ migration, cause }) => (
              <tr key={migration.id}>
                <td className="px-3 py-1.5">
                  <span className="break-all font-mono text-xs">{getMigrationPath(migration)}</span>
                  <PlannedCounts migration={migration} />
                  {migration.errors.map((error) => (
                    <p key={error} className="text-danger text-xs">
                      {error}
                    </p>
                  ))}
                </td>
                <td className="w-0 px-3 py-1.5">
                  {isCauseMixed && cause === SchemaChangeMigrationCause.DERIVED && (
                    <CauseTag cause={cause} />
                  )}
                </td>
                <td className="w-0 whitespace-nowrap px-3 py-1.5 text-right">
                  <SchemaChangeStatusText status={migration.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function MigrationPager({
  label,
  page,
  count,
  onPageChange,
}: {
  label: string;
  page: number;
  count: number;
  onPageChange: (page: number) => void;
}) {
  const { firstRow, lastRow } = getPageWindow(page, SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE, count);
  const lastPage = getTotalPages(count, SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE);

  return (
    <nav
      aria-label={`Pages of the migrations of ${label}`}
      className="flex items-center justify-between gap-2 rounded-md border bg-content px-3 py-1.5 text-foreground-muted text-xs"
    >
      <span className="tabular-nums">
        {formatNumberDisplay(firstRow)}–{formatNumberDisplay(lastRow)} of{" "}
        {pluralize(count, "migration")}
      </span>
      <span className="flex gap-1">
        <Button
          variant="ghost"
          size="sm"
          isDisabled={page <= 1}
          onPress={() => onPageChange(page - 1)}
        >
          Previous
        </Button>
        <Button
          variant="ghost"
          size="sm"
          isDisabled={page >= lastPage}
          onPress={() => onPageChange(page + 1)}
        >
          Next
        </Button>
      </span>
    </nav>
  );
}

export interface MigrationPageQuery {
  data: Page<MigrationItem> | undefined;
  error: Error | null;
  refetch: () => unknown;
}

interface SchemaChangeMigrationListProps {
  /** What the migrations belong to, for the label of the pager. */
  label: string;
  /** How many migrations there are on every page. */
  count: number;
  page: number;
  onPageChange: (page: number) => void;
  query: MigrationPageQuery;
}

/** Migrations ten at a time, each page grouped by type because one type often repeats on many kinds. */
export function SchemaChangeMigrationList({
  label,
  count,
  page,
  onPageChange,
  query: { data, error, refetch },
}: SchemaChangeMigrationListProps) {
  const isPaged = count > SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE;

  return (
    <div className="flex flex-col gap-4">
      {error ? (
        <SchemaChangeLoadFailed
          message={`Could not load the migrations: ${error.message}`}
          onRetry={refetch}
        />
      ) : data ? (
        groupMigrationsByName(data.items).map((group) => (
          <MigrationGroup
            key={group.migrationName}
            migrationName={group.migrationName}
            items={group.items}
            isPartOfAPage={isPaged}
          />
        ))
      ) : (
        <LoadingIndicator message="Loading migrations..." className="justify-start" />
      )}
      {isPaged && (
        <MigrationPager label={label} page={page} count={count} onPageChange={onPageChange} />
      )}
    </div>
  );
}
