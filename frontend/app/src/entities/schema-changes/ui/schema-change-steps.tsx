import React from "react";

import { SchemaChangeApplicationType } from "@/shared/api/graphql/generated/types";
import { CountBadge } from "@/shared/components/display/count-badge";
import { DateDisplay } from "@/shared/components/display/date-display";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import type { Page, SchemaChangeStep } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getMigrationErrors,
  getUnrepeatedErrors,
} from "@/entities/schema-changes/domain/rules/attempt-errors";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { LeftOutOperations } from "@/entities/schema-changes/ui/left-out-operations";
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

function StepMigrations({
  step,
  stepOffset,
  location,
}: {
  step: SchemaChangeStep;
  stepOffset: number;
  location: StepLocation;
}) {
  const [page, setPage] = React.useState(1);
  const offset = getOffset(page, SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE);
  const isLoaded = offset < step.migrations.items.length;
  const laterPage = useGetSchemaChangeStepMigrations(
    {
      ...location,
      stepId: step.id,
      stepOffset,
      offset,
    },
    { enabled: !isLoaded }
  );
  const migrations = isLoaded
    ? {
        ...step.migrations,
        items: step.migrations.items.slice(offset, offset + SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE),
      }
    : laterPage.data;

  return (
    <div className="flex flex-col gap-2">
      <h4 className="flex items-center gap-2 text-sm font-medium">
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
          error: isLoaded ? null : laterPage.error,
          refetch: laterPage.refetch,
        }}
      />
    </div>
  );
}

function StepCard({
  mainBranchName,
  step,
  stepOffset,
  location,
}: {
  step: SchemaChangeStep;
  stepOffset: number;
  location: StepLocation;
  mainBranchName: string;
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
          <h3 className="text-sm font-medium">
            {getApplicationTitle(application)}{" "}
            <Explanation label="Where this ran">
              {getDirectionLabel(step.direction, mainBranchName)}
            </Explanation>
          </h3>
          <SchemaChangeStatusText status={step.status} />
          <DateDisplay
            date={step.at ?? application.at}
            fullTimestamp
            className="text-sm text-foreground-muted tabular-nums"
          />
          <span className="text-sm text-foreground-muted">
            {step.migrations.count > 0
              ? pluralize(step.migrations.count, "migration")
              : "No migration"}
          </span>
        </div>
        {getUnrepeatedErrors([step.error], migrationErrors).map((error) => (
          <p key={error} className="text-sm text-danger">
            {error}
          </p>
        ))}
        {getUnrepeatedErrors([application.error], [step.error, ...migrationErrors]).map((error) => (
          <p key={error} className="text-sm text-danger">
            {formatEnumValue(application.status)}: {error}
          </p>
        ))}
      </div>

      {step.left_out_operations.length > 0 && (
        <LeftOutOperations mainBranchName={mainBranchName} leftOut={step.left_out_operations} />
      )}

      {step.migrations.count > 0 && (
        <StepMigrations step={step} stepOffset={stepOffset} location={location} />
      )}

      {step.validations.count > 0 && (
        <SchemaChangeValidations
          title="Validations"
          validations={step.validations}
          branchName={
            application.type === SchemaChangeApplicationType.MERGE ? undefined : application.branch
          }
        />
      )}
      {isMerge && application.final_validations.count > 0 && (
        <SchemaChangeValidations
          title="Final check of the merge"
          validations={application.final_validations}
        />
      )}
    </li>
  );
}

interface SchemaChangeStepsProps extends StepLocation {
  steps: Page<SchemaChangeStep>;
}

export function SchemaChangeSteps({ steps, ...location }: SchemaChangeStepsProps) {
  const defaultBranch = useDefaultBranch();
  const notShown = steps.count - steps.items.length;

  return (
    <section aria-labelledby="schema-change-steps-title" className="flex flex-col gap-4">
      <h2 id="schema-change-steps-title" className="text-base font-semibold">
        {pluralize(steps.count, "run")}{" "}
        <Explanation label="About runs">
          Each run records one attempt to apply this schema change when a user loaded schema files,
          applied a staged schema, merged a branch or rebased a branch. A run lists its migrations
          and validations.
        </Explanation>
      </h2>
      {steps.count === 0 ? (
        <p className="text-sm text-foreground-muted">This schema change has not run yet.</p>
      ) : (
        <ol className="flex flex-col gap-3">
          {steps.items.map((step, index) => (
            <StepCard
              mainBranchName={defaultBranch?.name ?? "the default branch"}
              key={step.id}
              step={step}
              stepOffset={index}
              location={location}
            />
          ))}
        </ol>
      )}
      {notShown > 0 && (
        <p className="text-xs text-foreground-muted">{pluralize(notShown, "more run")} not shown</p>
      )}
    </section>
  );
}
