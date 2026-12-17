import { Button } from "@infrahub/ui";
import React from "react";

import {
  SchemaChangeMigrationCause,
  type SchemaChangeStatus,
} from "@/shared/api/graphql/generated/types";
import { CountBadge } from "@/shared/components/display/count-badge";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { TablePagination } from "@/shared/components/table/table-pagination";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type { SchemaChangeImpact } from "@/entities/schema-changes/domain/model/schema-change";
import {
  groupOperationsByEffect,
  type OperationFailures,
} from "@/entities/schema-changes/domain/rules/schema-operation-effect";
import type { OnMainLocation } from "@/entities/schema-changes/ui/operation-on-main";
import { useOperationTarget } from "@/entities/schema-changes/ui/operation-target";
import { useGetSchemaChangeOperations } from "@/entities/schema-changes/ui/queries/get-schema-change-operations.query";
import { SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import {
  EFFECT_DOT,
  EFFECT_TITLE,
  getEffectGroupTitleId,
  getEffectTense,
  getOperationRowId,
} from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { CauseTag } from "@/entities/schema-changes/ui/schema-change-migration-list";
import { SchemaChangeOperationRow } from "@/entities/schema-changes/ui/schema-change-operation-row";

// Past this many, the operations without a migration wait behind a button, so the ones that touched data stay in view.
const NO_MIGRATION_SHOWN_MAX = 3;

interface SchemaChangeOperationsProps {
  schemaChangeId: string;
  /** The status of the schema change, which says whether its effects on the data happened yet. */
  status: SchemaChangeStatus;
  /** The operations that a failed validation marks as failed. */
  failures: OperationFailures;
  /** The impact of a staged schema change, which says what each operation would do. */
  impact: SchemaChangeImpact | null;
  /** The merge check of the revision, which says what the merge would do with each operation; null when the view shows none. */
  onMainLocation: OnMainLocation | null;
}

export function SchemaChangeOperations({
  schemaChangeId,
  status,
  failures,
  impact,
  onMainLocation,
}: SchemaChangeOperationsProps) {
  const [page, setPage] = React.useState(1);
  // Undefined until the reader opens or closes a row: the first failed operation opens on its own.
  const [openPosition, setOpenPosition] = React.useState<number | null>();
  const [isNoMigrationShown, setIsNoMigrationShown] = React.useState(false);
  const { data, error, refetch } = useGetSchemaChangeOperations({
    schemaChangeId,
    offset: getOffset(page, SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE),
  });

  const { target, setTarget } = useOperationTarget();
  // The operation whose row scrolls into view once it renders open.
  const [scrollPosition, setScrollPosition] = React.useState<number | null>(null);
  const targetPosition = target?.schemaChangeId === schemaChangeId ? target.position : null;
  const isTargetShown = !!data?.items.some(({ position }) => position === targetPosition);

  // The overview of the merge selects an operation: its page loads, its row opens and takes the focus.
  React.useEffect(() => {
    if (targetPosition === null) return;
    const targetPage = Math.floor(targetPosition / SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE) + 1;
    if (page !== targetPage) {
      setPage(targetPage);
      return;
    }
    if (!isTargetShown) return;
    setOpenPosition(targetPosition);
    setIsNoMigrationShown(true);
    setScrollPosition(targetPosition);
    setTarget(null);
  }, [targetPosition, page, isTargetShown, setTarget]);

  React.useEffect(() => {
    if (scrollPosition === null) return;
    const row = document.getElementById(getOperationRowId(scrollPosition));
    row?.scrollIntoView({ block: "start" });
    row?.focus({ preventScroll: true });
    setScrollPosition(null);
  }, [scrollPosition]);

  const groups = data ? groupOperationsByEffect(data.items, failures) : [];
  const firstFailed = groups.find((group) => group.effect === "FAILED")?.operations[0];
  const shownPosition = openPosition === undefined ? firstFailed?.position : openPosition;

  return (
    <section aria-labelledby="schema-change-operations-title" className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 id="schema-change-operations-title" className="font-semibold text-base">
          {data ? pluralize(data.count, "operation") : "Operations"}
        </h2>
        <p className="max-w-prose text-pretty text-foreground-muted text-sm">
          Each operation is one change to the schema, and starts the migrations listed under it. A
          migration marked <CauseTag cause={SchemaChangeMigrationCause.DERIVED} /> runs on a kind
          the operation does not name: schema processing applies the change there, for example on
          the kinds that inherit a generic.
        </p>
      </div>

      {error ? (
        <SchemaChangeLoadFailed
          message={`Could not load the operations: ${error.message}`}
          onRetry={refetch}
        />
      ) : !data ? (
        <LoadingIndicator message="Loading operations..." className="justify-start" />
      ) : (
        <>
          {groups.map(({ effect, operations }) => {
            const isCollapsed =
              effect === "NO_MIGRATION" &&
              groups.length > 1 &&
              operations.length > NO_MIGRATION_SHOWN_MAX &&
              !isNoMigrationShown;
            const titleId = getEffectGroupTitleId(effect);

            return (
              <section key={effect} aria-labelledby={titleId} className="flex flex-col gap-2">
                <h3
                  id={titleId}
                  tabIndex={-1}
                  className="flex scroll-mt-4 items-center gap-2 font-medium text-sm outline-none"
                >
                  <span
                    aria-hidden="true"
                    className={classNames("size-2 rounded-full", EFFECT_DOT[effect])}
                  />
                  {EFFECT_TITLE[getEffectTense(status)][effect]}
                  <CountBadge count={operations.length} variant="pill" />
                </h3>
                {isCollapsed ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="self-start"
                    onPress={() => setIsNoMigrationShown(true)}
                  >
                    Show the {pluralize(operations.length, "operation")}
                  </Button>
                ) : (
                  <ul className="flex flex-col divide-y overflow-hidden rounded-lg border bg-content">
                    {operations.map((operation) => (
                      <SchemaChangeOperationRow
                        key={operation.position}
                        schemaChangeId={schemaChangeId}
                        onMainLocation={onMainLocation}
                        operation={operation}
                        effect={effect}
                        tense={getEffectTense(status)}
                        impact={impact}
                        isOpen={shownPosition === operation.position}
                        onToggle={() =>
                          setOpenPosition(
                            shownPosition === operation.position ? null : operation.position
                          )
                        }
                      />
                    ))}
                  </ul>
                )}
              </section>
            );
          })}
          {data.count > SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE && (
            <TablePagination
              aria-label="Pages of operations"
              page={page}
              pageSize={SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE}
              totalCount={data.count}
              onPageChange={setPage}
            />
          )}
        </>
      )}
    </section>
  );
}
