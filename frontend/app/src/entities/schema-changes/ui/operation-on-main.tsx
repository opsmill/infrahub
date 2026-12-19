import React from "react";

import { CountBadge } from "@/shared/components/display/count-badge";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type {
  BeforeMergeStep,
  BeforeMergeValidation,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeOperation } from "@/entities/schema-changes/domain/model/schema-change";
import { isStepResultIncomplete } from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import type { OperationOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getOperationPath } from "@/entities/schema-changes/domain/rules/schema-operation";
import { PagedFailingObjects } from "@/entities/schema-changes/ui/paged-failing-objects";
import { useGetBeforeMergeFailingNodes } from "@/entities/schema-changes/ui/queries/get-before-merge-failing-nodes.query";
import { SCHEMA_CHANGE_FAILING_NODES_LIMIT } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import {
  formatEnumValue,
  getMigrationLabel,
} from "@/entities/schema-changes/ui/schema-change.view";
import { LoadedMigrationList } from "@/entities/schema-changes/ui/schema-change-migration-list";

/** Where the merge check of an operation is read: the branch that holds the result, the result, and the label for the objects it checks. */
export interface MergeOperationLocation {
  branchName: string;
  targetLabel: string;
  resultId: string;
  step: BeforeMergeStep;
}

function MergeFailingObjects({
  location,
  validation,
}: {
  location: MergeOperationLocation;
  validation: BeforeMergeValidation;
}) {
  const [page, setPage] = React.useState(1);
  const laterPage = useGetBeforeMergeFailingNodes(
    {
      branchName: location.branchName,
      resultId: location.resultId,
      stepPosition: location.step.position,
      validationPosition: validation.position,
      offset: getOffset(page, SCHEMA_CHANGE_FAILING_NODES_LIMIT),
    },
    { enabled: page > 1 }
  );

  return (
    <PagedFailingObjects
      label={`Pages of the objects that fail ${validation.path} on ${location.targetLabel}`}
      firstPage={validation.failing_nodes}
      laterPage={laterPage}
      page={page}
      onPageChange={setPage}
    />
  );
}

interface MergeOperationDetailsProps {
  location: MergeOperationLocation;
  result: OperationOnMain;
  operation: SchemaChangeOperation;
}

/** What the merge would do with one operation on the other side. */
export function MergeOperationDetails({ location, result, operation }: MergeOperationDetailsProps) {
  const target = location.targetLabel;
  const incomplete = isStepResultIncomplete(location.step);
  const headingId = `schema-change-operation-merge-${operation.position}`;

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <h4 id={headingId} className="font-medium text-sm">
        On {target}
      </h4>

      {result.state === "NOT_CHECKED" && (
        <p className="text-foreground-muted text-sm">
          Not checked against {target}: the merge would be refused before this operation.
        </p>
      )}

      {result.leftOut && (
        <p className="text-sm">
          The merge would leave this operation out on {target}:{" "}
          <span className="text-foreground-muted">{formatEnumValue(result.leftOut.reason)}</span>
        </p>
      )}

      {incomplete && result.state !== "NOT_CHECKED" && (
        <p className="text-foreground-muted text-sm">Only part of this check is available.</p>
      )}

      {result.failedValidations.map((validation) => (
        <div key={validation.id} className="flex flex-col gap-1.5">
          <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
            <span className="wrap-anywhere font-mono text-xs">{validation.path}</span>
            <span className="text-foreground-muted">
              {getMigrationLabel(validation.constraint_name)}
            </span>
            {validation.failing_nodes.total > 0 && (
              <span className="text-danger tabular-nums">
                {pluralize(validation.failing_nodes.total, "object")} would fail on {target}
              </span>
            )}
          </p>
          {validation.error && <p className="text-danger text-sm">{validation.error}</p>}
          {validation.failing_nodes.total > 0 && (
            <MergeFailingObjects location={location} validation={validation} />
          )}
        </div>
      ))}

      {result.state !== "NOT_CHECKED" &&
        (result.migrations.length > 0 ? (
          <div className="flex flex-col gap-2">
            <h5 className="flex items-center gap-2 font-medium text-sm">
              Migrations on {target}
              <CountBadge count={result.migrations.length} variant="pill" />
            </h5>
            <LoadedMigrationList
              label={`${getOperationPath(operation)} on ${target}`}
              items={result.migrations}
            />
          </div>
        ) : (
          !result.leftOut &&
          !incomplete && <p className="text-foreground-muted text-sm">No migration on {target}.</p>
        ))}
    </section>
  );
}
