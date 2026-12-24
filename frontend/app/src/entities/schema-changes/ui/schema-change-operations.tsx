import React from "react";

import {
  SchemaChangeMigrationCause,
  type SchemaChangeStatus,
} from "@/shared/api/graphql/generated/types";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { TablePagination } from "@/shared/components/table/table-pagination";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type { SchemaChangeImpact } from "@/entities/schema-changes/domain/model/schema-change";
import { indexStepOperations } from "@/entities/schema-changes/domain/rules/before-merge-result";
import {
  groupOperationsByEffect,
  type OperationFailures,
} from "@/entities/schema-changes/domain/rules/schema-operation-effect";
import { hasCalculatedImpact } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { MainChangeOperationGroups } from "@/entities/schema-changes/ui/main-change-operation-groups";
import { OperationGroup } from "@/entities/schema-changes/ui/operation-group";
import type { MergeOperationLocation } from "@/entities/schema-changes/ui/operation-on-main";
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
  onMainLocation: MergeOperationLocation | null;
}

export function SchemaChangeOperations(
  props: SchemaChangeOperationsProps | { schemaChangeId: string; fromMain: MergeOperationLocation }
) {
  const { schemaChangeId } = props;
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

  const step = "onMainLocation" in props ? props.onMainLocation?.step : undefined;
  const operationAt = step ? indexStepOperations(step) : undefined;
  const groups =
    data && "failures" in props
      ? groupOperationsByEffect(
          data.items,
          props.failures,
          props.status !== "STAGED"
            ? "PAST"
            : hasCalculatedImpact(props.impact)
              ? "PLANNED"
              : "UNKNOWN"
        )
      : [];
  const firstFailed = groups.find((group) => group.effect === "FAILED")?.operations[0];
  const shownPosition = openPosition === undefined ? firstFailed?.position : openPosition;

  return (
    <section aria-labelledby="schema-change-operations-title" className="flex flex-col gap-4">
      <h2 id="schema-change-operations-title" className="font-semibold text-base">
        {data ? pluralize(data.count, "operation") : "Operations"}{" "}
        {"fromMain" in props && <>on {props.fromMain.targetLabel} </>}
        <Explanation label="About operations">
          An operation is one change to the schema. A migration’s cause is{" "}
          <CauseTag cause={SchemaChangeMigrationCause.STATED} /> when the operation directly changes
          the value a migration uses. It is <CauseTag cause={SchemaChangeMigrationCause.DERIVED} />{" "}
          when Infrahub calculates that value from the operation. For example, making a field unique
          also updates the uniqueness constraints of its kind.
        </Explanation>
      </h2>

      {error ? (
        <SchemaChangeLoadFailed
          message={`Could not load the operations: ${error.message}`}
          onRetry={refetch}
        />
      ) : !data ? (
        <LoadingIndicator message="Loading operations..." className="justify-start" />
      ) : (
        <>
          {"fromMain" in props ? (
            <MainChangeOperationGroups
              openPosition={openPosition}
              setOpenPosition={setOpenPosition}
              operations={data.items}
              location={props.fromMain}
            />
          ) : (
            groups.map(({ effect, operations }) => {
              const isCollapsed =
                effect === "NO_MIGRATION" &&
                groups.length > 1 &&
                operations.length > NO_MIGRATION_SHOWN_MAX &&
                !isNoMigrationShown;
              const titleId = getEffectGroupTitleId(effect);

              return (
                <OperationGroup
                  key={effect}
                  titleId={titleId}
                  dot={EFFECT_DOT[effect]}
                  title={EFFECT_TITLE[getEffectTense(props.status)][effect]}
                  count={operations.length}
                  onShow={isCollapsed ? () => setIsNoMigrationShown(true) : undefined}
                >
                  {operations.map((operation) => (
                    <SchemaChangeOperationRow
                      key={operation.position}
                      schemaChangeId={schemaChangeId}
                      onMainLocation={props.onMainLocation}
                      onMain={operationAt?.(operation.position) ?? null}
                      operation={operation}
                      effect={effect}
                      tense={getEffectTense(props.status)}
                      impact={props.impact}
                      isOpen={shownPosition === operation.position}
                      onToggle={() =>
                        setOpenPosition(
                          shownPosition === operation.position ? null : operation.position
                        )
                      }
                    />
                  ))}
                </OperationGroup>
              );
            })
          )}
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
