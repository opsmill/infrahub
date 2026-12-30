import { CountBadge } from "@/shared/components/display/count-badge";
import { pluralize } from "@/shared/utils/string";

import type { BeforeMergeStep } from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeOperation } from "@/entities/schema-changes/domain/model/schema-change";
import { isStepResultIncomplete } from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import type { OperationOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getOperationPath } from "@/entities/schema-changes/domain/rules/schema-operation";
import { PagedFailingObjects } from "@/entities/schema-changes/ui/paged-failing-objects";
import {
  getLeftOutReason,
  getMigrationLabel,
} from "@/entities/schema-changes/ui/schema-change.view";
import { LoadedMigrationList } from "@/entities/schema-changes/ui/schema-change-migration-list";

/** Where the merge check of an operation is read: the branch that holds the result, the result, and the label for the objects it checks. */
export interface MergeOperationLocation {
  branchName: string;
  targetLabel: string;
  mainBranchName: string;
  historical?: boolean;
  resultId: string;
  step: BeforeMergeStep;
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
      <h4 id={headingId} className="text-sm font-medium">
        On {target}
        {location.historical && " at the last check"}
      </h4>

      {result.state === "NOT_CHECKED" && (
        <p className="text-sm text-foreground-muted">
          Not checked because the merge would stop before this operation.
        </p>
      )}

      {result.leftOut && (
        <p className="text-sm">
          The merge would leave this operation out.{" "}
          <span className="text-foreground-muted">
            {getLeftOutReason(result.leftOut.reason, location.mainBranchName)}
          </span>
        </p>
      )}

      {incomplete && result.state !== "NOT_CHECKED" && (
        <p className="text-sm text-foreground-muted">
          Only some pre-merge schema check results are available.
        </p>
      )}

      {result.failedValidations.map((validation) => (
        <div key={validation.id} className="flex flex-col gap-1.5">
          <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
            <span className="font-mono text-xs wrap-anywhere">{validation.path}</span>
            <span className="text-foreground-muted">
              {getMigrationLabel(validation.constraint_name)}
            </span>
            {validation.failing_nodes.total > 0 && (
              <span className="text-danger tabular-nums">
                {pluralize(validation.failing_nodes.total, "object")} would fail on {target}
              </span>
            )}
          </p>
          {validation.error && <p className="text-sm text-danger">{validation.error}</p>}
          {validation.failing_nodes.total > 0 && (
            <PagedFailingObjects
              branchName={location.branchName}
              resultId={location.resultId}
              source={{ kind: "step", position: location.step.position }}
              label={`Pages of the objects that fail ${validation.path} on ${location.targetLabel}`}
              validation={validation}
            />
          )}
        </div>
      ))}

      {result.state !== "NOT_CHECKED" &&
        (result.migrations.length > 0 ? (
          <div className="flex flex-col gap-2">
            <h5 className="flex items-center gap-2 text-sm font-medium">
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
          !incomplete && <p className="text-sm text-foreground-muted">No migration on {target}.</p>
        ))}
    </section>
  );
}
