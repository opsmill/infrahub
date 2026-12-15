import { useState } from "react";

import { SchemaChangeApplicationType } from "@/shared/api/graphql/generated/types";
import { CountBadge } from "@/shared/components/display/count-badge";
import { DateDisplay } from "@/shared/components/display/date-display";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type {
  LeftOutOperation,
  Page,
  SchemaChangeStep,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  getMigrationErrors,
  getUnrepeatedErrors,
} from "@/entities/schema-changes/domain/rules/attempt-errors";
import { getOperationTitle } from "@/entities/schema-changes/domain/rules/schema-operation";
import { useGetSchemaChangeStepMigrations } from "@/entities/schema-changes/ui/queries/get-schema-change-step-migrations.query";
import { SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import {
  formatEnumValue,
  getApplicationTitle,
  getDirectionLabel,
  getStepCardId,
} from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeMigrationList } from "@/entities/schema-changes/ui/schema-change-migration-list";
import { SchemaChangeStatusText } from "@/entities/schema-changes/ui/schema-change-status-text";
import { SchemaChangeValidations } from "@/entities/schema-changes/ui/schema-change-validations";

interface StepLocation {
  schemaChangeId: string;
}

function LeftOutOperations({ leftOut }: { leftOut: LeftOutOperation[] }) {
  return (
    <div className="flex flex-col gap-1.5">
      <h4 className="flex items-center gap-2 font-medium text-sm">
        Operations left out
        <CountBadge count={leftOut.length} variant="pill" />
      </h4>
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
  const laterPage = useGetSchemaChangeStepMigrations(
    {
      ...location,
      stepId: step.id,
      stepOffset,
      offset: getOffset(page, SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE),
    },
    { enabled: !isFirstPage }
  );
  const migrations = isFirstPage ? step.migrations : laterPage.data;

  return (
    <div className="flex flex-col gap-2">
      <h4 className="flex items-center gap-2 font-medium text-sm">
        Migrations
        <CountBadge count={step.migrations.count} variant="pill" />
      </h4>
      <SchemaChangeMigrationList
        label={getApplicationTitle(step.application)}
        count={step.migrations.count}
        page={page}
        onPageChange={setPage}
        query={{
          data: migrations && {
            count: migrations.count,
            items: migrations.items.map((migration) => ({ migration })),
          },
          error: isFirstPage ? null : laterPage.error,
          refetch: laterPage.refetch,
        }}
      />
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
  const isMerge = application.type === SchemaChangeApplicationType.MERGE;
  const migrationErrors = getMigrationErrors(step.migrations.items);

  return (
    <li
      id={getStepCardId(step.id)}
      tabIndex={-1}
      className="flex scroll-mt-4 flex-col gap-4 rounded-lg border bg-content p-4 outline-none sm:p-5"
    >
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h3 className="font-medium text-sm">{getApplicationTitle(application)}</h3>
          <SchemaChangeStatusText status={step.status} />
          <DateDisplay
            date={step.at ?? application.at}
            fullTimestamp
            className="text-foreground-muted text-sm tabular-nums"
          />
          <span className="text-foreground-muted text-sm">
            {step.migrations.count > 0
              ? pluralize(step.migrations.count, "migration")
              : "No migration"}
          </span>
        </div>
        <p className="text-foreground-muted text-sm">{getDirectionLabel(step.direction)}</p>
        {getUnrepeatedErrors([step.error], migrationErrors).map((error) => (
          <p key={error} className="text-danger text-sm">
            {error}
          </p>
        ))}
        {getUnrepeatedErrors([application.error], [step.error, ...migrationErrors]).map((error) => (
          <p key={error} className="text-danger text-sm">
            {formatEnumValue(application.status)}: {error}
          </p>
        ))}
      </div>

      {step.left_out_operations.length > 0 && (
        <LeftOutOperations leftOut={step.left_out_operations} />
      )}

      {step.migrations.count > 0 && (
        <StepMigrations step={step} stepOffset={stepOffset} location={location} />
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
    <section aria-labelledby="schema-change-steps-title" className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 id="schema-change-steps-title" className="font-semibold text-base">
          {pluralize(steps.count, "step")}
        </h2>
        <p className="max-w-prose text-pretty text-foreground-muted text-sm">
          Each load, merge or rebase that applied this schema change, with the migrations it ran and
          the validations it checked.
        </p>
      </div>
      {steps.count === 0 ? (
        <p className="text-foreground-muted text-sm">
          No load, merge or rebase applied this schema change.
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
