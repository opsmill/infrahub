import React from "react";

import { CountBadge } from "@/shared/components/display/count-badge";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type {
  BeforeMergeStep,
  BeforeMergeValidation,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeOperation } from "@/entities/schema-changes/domain/model/schema-change";
import type { OperationOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getOperationPath } from "@/entities/schema-changes/domain/rules/schema-operation";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useGetBeforeMergeFailingNodes } from "@/entities/schema-changes/ui/queries/get-before-merge-failing-nodes.query";
import {
  SCHEMA_CHANGE_FAILING_NODES_LIMIT,
  SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import {
  formatEnumValue,
  getHiddenFailingObjectsText,
  getMigrationLabel,
} from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SchemaChangeMigrationList } from "@/entities/schema-changes/ui/schema-change-migration-list";
import { SchemaChangePageNav } from "@/entities/schema-changes/ui/schema-change-page-nav";
import { FailingNodeLink } from "@/entities/schema-changes/ui/schema-change-validations";

/** Where the merge check of an operation is read: the branch that holds the result, and the branch that the merge changes. */
export interface OnMainLocation {
  branchName: string;
  mainBranchName: string;
  step: BeforeMergeStep;
}

function FailingObjectsOnMain({
  location,
  validation,
}: {
  location: OnMainLocation;
  validation: BeforeMergeValidation;
}) {
  const [page, setPage] = React.useState(1);
  const mainBranchParam = useBranchQueryParam(location.mainBranchName);
  const isFirstPage = page === 1;
  const laterPage = useGetBeforeMergeFailingNodes(
    {
      branchName: location.branchName,
      stepPosition: location.step.position,
      validationPosition: validation.position,
      offset: getOffset(page, SCHEMA_CHANGE_FAILING_NODES_LIMIT),
    },
    { enabled: !isFirstPage }
  );
  const failingNodes = isFirstPage ? validation.failing_nodes : laterPage.data;
  const { count, hidden_count: hiddenCount, total } = validation.failing_nodes;
  const kept = count + hiddenCount;

  return (
    <div className="flex flex-col gap-1.5">
      {!isFirstPage && laterPage.error ? (
        <SchemaChangeLoadFailed
          message={`Could not load the failing objects: ${laterPage.error.message}`}
          onRetry={laterPage.refetch}
        />
      ) : (
        <ul className="flex flex-col divide-y rounded-md border bg-content">
          {failingNodes?.items.map((node) => (
            <FailingNodeLink key={node.id} node={node} branchParam={mainBranchParam} />
          ))}
        </ul>
      )}
      {count > SCHEMA_CHANGE_FAILING_NODES_LIMIT && (
        <SchemaChangePageNav
          label={`Pages of the objects that fail ${validation.path} on ${location.mainBranchName}`}
          page={page}
          pageSize={SCHEMA_CHANGE_FAILING_NODES_LIMIT}
          count={count}
          unit="object"
          onPageChange={setPage}
        />
      )}
      {total > kept && (
        <p className="text-foreground-muted text-xs">
          The check kept {kept} of the {pluralize(total, "object")} that would fail.
        </p>
      )}
      {hiddenCount > 0 && (
        <p className="text-foreground-muted text-xs">{getHiddenFailingObjectsText(hiddenCount)}</p>
      )}
    </div>
  );
}

function MigrationsOnMain({ onMain, label }: { onMain: OperationOnMain; label: string }) {
  const [page, setPage] = React.useState(1);
  const offset = getOffset(page, SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE);
  const items = onMain.migrations.slice(offset, offset + SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE);

  return (
    <SchemaChangeMigrationList
      label={label}
      count={onMain.migrations.length}
      page={page}
      onPageChange={setPage}
      query={{ data: { count: onMain.migrations.length, items }, error: null, refetch: () => {} }}
    />
  );
}

interface OperationOnMainDetailsProps {
  location: OnMainLocation;
  onMain: OperationOnMain;
  operation: SchemaChangeOperation;
}

/** What the merge into the default branch would do with one operation: left out, failing objects, migrations. */
export function OperationOnMainDetails({
  location,
  onMain,
  operation,
}: OperationOnMainDetailsProps) {
  const main = location.mainBranchName;
  const headingId = `schema-change-operation-on-main-${operation.position}`;

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <h4 id={headingId} className="font-medium text-sm">
        On {main}
      </h4>

      {onMain.state === "NOT_CHECKED" && (
        <p className="text-foreground-muted text-sm">
          Not checked against {main}: the merge would be refused before this operation.
        </p>
      )}

      {onMain.leftOut && (
        <p className="text-sm">
          The merge would leave this operation out on {main}:{" "}
          <span className="text-foreground-muted">{formatEnumValue(onMain.leftOut.reason)}</span>
        </p>
      )}

      {onMain.failedValidations.map((validation) => (
        <div key={validation.id} className="flex flex-col gap-1.5">
          <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
            <span className="wrap-anywhere font-mono text-xs">{validation.path}</span>
            <span className="text-foreground-muted">
              {getMigrationLabel(validation.constraint_name)}
            </span>
            {validation.failing_nodes.total > 0 && (
              <span className="text-danger tabular-nums">
                {pluralize(validation.failing_nodes.total, "object")} would fail on {main}
              </span>
            )}
          </p>
          {validation.error && <p className="text-danger text-sm">{validation.error}</p>}
          {validation.failing_nodes.count > 0 && (
            <FailingObjectsOnMain location={location} validation={validation} />
          )}
        </div>
      ))}

      {onMain.state !== "NOT_CHECKED" &&
        (onMain.migrations.length > 0 ? (
          <div className="flex flex-col gap-2">
            <h5 className="flex items-center gap-2 font-medium text-sm">
              Migrations on {main}
              <CountBadge count={onMain.migrations.length} variant="pill" />
            </h5>
            <MigrationsOnMain onMain={onMain} label={`${getOperationPath(operation)} on ${main}`} />
          </div>
        ) : (
          !onMain.leftOut && (
            <p className="text-foreground-muted text-sm">No migration on {main}.</p>
          )
        ))}
    </section>
  );
}
