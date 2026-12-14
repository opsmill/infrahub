import { useState } from "react";

import { SchemaChangeApplicationType } from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { TablePagination } from "@/shared/components/table/table-pagination";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type {
  LeftOutOperation,
  Page,
  SchemaChangeStep,
} from "@/entities/schema-changes/domain/model/schema-change";
import { getOperationTitle } from "@/entities/schema-changes/domain/rules/schema-operation";
import { useGetSchemaChangeStepMigrations } from "@/entities/schema-changes/ui/queries/get-schema-change-step-migrations.query";
import { SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import {
  formatEnumValue,
  getApplicationTitle,
  getDirectionLabel,
} from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeMigrationGroups } from "@/entities/schema-changes/ui/schema-change-migration-groups";
import { SchemaChangeStatusBadge } from "@/entities/schema-changes/ui/schema-change-status-badge";
import { SchemaChangeValidations } from "@/entities/schema-changes/ui/schema-change-validations";

interface StepLocation {
  schemaChangeId: string;
  offsetHint: number;
}

function LeftOutOperations({ leftOut }: { leftOut: LeftOutOperation[] }) {
  return (
    <div className="flex flex-col gap-1.5">
      <h5 className="font-medium text-sm">Operations left out</h5>
      <ul className="flex flex-col gap-1 text-sm">
        {leftOut.map(({ operation, reason }) => (
          <li key={operation.position}>
            {getOperationTitle(operation)}
            <span className="text-foreground-muted"> · {formatEnumValue(reason)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function StepMigrations({
  step,
  stepOffset,
  location,
}: {
  step: SchemaChangeStep;
  stepOffset: number;
  location: StepLocation;
}) {
  const [page, setPage] = useState(1);
  const isFirstPage = page === 1;
  const { data, error, isPending } = useGetSchemaChangeStepMigrations(
    {
      ...location,
      stepId: step.id,
      stepOffset,
      offset: getOffset(page, SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE),
    },
    { enabled: !isFirstPage }
  );
  const migrations = isFirstPage ? step.migrations : data;

  return (
    <div className="flex flex-col gap-1.5">
      <h5 className="font-medium text-sm">
        Migrations
        <span className="ml-2 text-foreground-muted tabular-nums">{step.migrations.count}</span>
      </h5>
      {!isFirstPage && isPending && <LoadingIndicator className="justify-start" />}
      {!isFirstPage && error && (
        <p className="text-danger text-sm">Could not load the migrations: {error.message}</p>
      )}
      {migrations && (
        <SchemaChangeMigrationGroups items={migrations.items.map((migration) => ({ migration }))} />
      )}
      {step.migrations.count > SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE && (
        <TablePagination
          aria-label={`Pages of the migrations of ${getApplicationTitle(step.application)}`}
          page={page}
          pageSize={SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE}
          totalCount={step.migrations.count}
          onPageChange={setPage}
        />
      )}
    </div>
  );
}

function StepCard({
  step,
  stepOffset,
  location,
}: {
  step: SchemaChangeStep;
  stepOffset: number;
  location: StepLocation;
}) {
  const { application } = step;
  const title = getApplicationTitle(application);
  const isMerge = application.type === SchemaChangeApplicationType.MERGE;

  return (
    <li className="flex flex-col gap-3 rounded-lg border bg-content p-4">
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="font-medium text-sm">{title}</h4>
          <SchemaChangeStatusBadge status={step.status} />
          <DateDisplay date={step.at ?? application.at} className="text-foreground-muted" />
        </div>
        <p className="text-foreground-muted text-sm">{getDirectionLabel(step.direction)}</p>
        {step.error && <p className="text-danger text-sm">{step.error}</p>}
        {application.error && application.error !== step.error && (
          <p className="text-danger text-sm">
            {formatEnumValue(application.status)}: {application.error}
          </p>
        )}
      </div>

      {step.left_out_operations.length > 0 && (
        <LeftOutOperations leftOut={step.left_out_operations} />
      )}

      {step.migrations.count > 0 ? (
        <StepMigrations step={step} stepOffset={stepOffset} location={location} />
      ) : (
        <p className="text-foreground-muted text-sm">No migration ran in this step.</p>
      )}

      {step.validations.count > 0 && (
        <SchemaChangeValidations
          title="Validations"
          validations={step.validations}
          branchName={application.branch}
        />
      )}
      {isMerge && application.final_validations.count > 0 && (
        <SchemaChangeValidations
          title="Validations of the merge"
          validations={application.final_validations}
          branchName={application.branch}
        />
      )}
    </li>
  );
}

interface SchemaChangeStepsProps extends StepLocation {
  steps: Page<SchemaChangeStep>;
}

export function SchemaChangeSteps({ steps, ...location }: SchemaChangeStepsProps) {
  const notShown = steps.count - steps.items.length;

  return (
    <section aria-labelledby="schema-change-steps-title" className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <h3 id="schema-change-steps-title" className="font-semibold text-base">
          Steps
          <span className="ml-2 text-foreground-muted tabular-nums">{steps.count}</span>
        </h3>
        <p className="text-foreground-muted text-sm">
          Each load or merge that applied this schema change.
        </p>
      </div>
      {steps.count === 0 ? (
        <p className="text-foreground-muted text-sm">
          No load or merge applied this schema change.
        </p>
      ) : (
        <ol className="flex flex-col gap-3">
          {steps.items.map((step, index) => (
            <StepCard key={step.id} step={step} stepOffset={index} location={location} />
          ))}
        </ol>
      )}
      {notShown > 0 && (
        <p className="text-foreground-muted text-xs">
          {pluralize(notShown, "more step")} not shown
        </p>
      )}
    </section>
  );
}
