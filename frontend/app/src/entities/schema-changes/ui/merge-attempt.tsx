import { Button } from "@infrahub/ui";
import React from "react";

import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";
import { pluralize } from "@/shared/utils/string";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import type { MergeApplication } from "@/entities/schema-changes/domain/model/merge-application";
import type {
  SchemaChangeDetail,
  SchemaChangeMigration,
  SchemaChangeSummary,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  getMigrationErrors,
  getUnrepeatedErrors,
} from "@/entities/schema-changes/domain/rules/attempt-errors";
import {
  countStepsByStatus,
  findRevisionMergeStep,
  getFailedStep,
  getMergeAttemptPlace,
  getNotAppliedMigrations,
  isMergeAttemptShown,
} from "@/entities/schema-changes/domain/rules/merge-application";
import {
  formatSchemaChangeVersion,
  getSchemaChangeTitle,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import { isFailedValidation } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import {
  getMergeAttemptSentence,
  getMergeStepRowText,
} from "@/entities/schema-changes/ui/attempt.view";
import {
  AttemptError,
  AttemptStatusText,
  NotAppliedMigrations,
} from "@/entities/schema-changes/ui/attempt-parts";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useSchemaChangeLink } from "@/entities/schema-changes/ui/hooks/use-schema-change-link";
import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import { LeftOutOperations } from "@/entities/schema-changes/ui/left-out-operations";
import { useGetMergeApplication } from "@/entities/schema-changes/ui/queries/get-merge-application.query";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import {
  formatEnumValue,
  getMigrationLabel,
  getStatusLook,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";
import { useLoadedSchemaChanges } from "@/entities/schema-changes/ui/schema-change-history";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SummaryRow } from "@/entities/schema-changes/ui/schema-change-summary-parts";
import { FailingNodeList } from "@/entities/schema-changes/ui/schema-change-validations";

const STEPS_SHOWN = 8;

function EndedAt({ date }: { date: string }) {
  return (
    <span className="inline-flex items-center gap-1 text-foreground-muted text-xs">
      Ended
      <DateDisplay
        date={date}
        fullTimestamp
        containerClassName="inline-flex"
        className="tabular-nums"
      />
    </span>
  );
}

/**
 * A failed validation of the final check of a merge, with its failing objects linked on the branch,
 * which holds every object that the merge brings to the default branch.
 */
function FinalValidation({
  validation,
  branchName,
}: {
  validation: SchemaChangeValidation;
  branchName: string;
}) {
  const branchParam = useBranchQueryParam(branchName);

  return (
    <li className="flex min-w-0 flex-col gap-1">
      <span className="flex min-w-0 flex-wrap items-center gap-x-2">
        <AttemptStatusText status={validation.result} />
        <span className="font-mono text-xs">{validation.constraint_name}</span>
        <span className="text-foreground-muted text-xs">on</span>
        <span className="wrap-anywhere font-mono text-xs">{validation.path}</span>
        {validation.failing_nodes.total > 0 && (
          <span className="text-foreground-muted text-xs tabular-nums">
            {pluralize(validation.failing_nodes.total, "failing object")}
          </span>
        )}
      </span>
      {validation.error && <span className="text-danger text-xs">{validation.error}</span>}
      {validation.cause_positions.length === 0 && (
        <span className="text-foreground-muted text-xs">No cause recorded.</span>
      )}
      {validation.failing_nodes.total > 0 && (
        <FailingNodeList
          failingNodes={validation.failing_nodes}
          branchParam={branchParam}
          aria-label={`Failing objects of ${getMigrationLabel(validation.constraint_name)}`}
        />
      )}
    </li>
  );
}

/** A schema change of another branch that the merge ran, such as one of the default branch, linked to its branch's history. */
function OtherBranchStepLink({
  summary,
  schemaChangeId,
  branchName,
}: {
  summary: string;
  schemaChangeId: string;
  branchName: string;
}) {
  const link = useSchemaChangeLink(schemaChangeId, branchName);
  return (
    <Link to={link} className="min-w-0 grow truncate text-xs">
      {summary}
      <span className="text-foreground-muted"> · {branchName}</span>
    </Link>
  );
}

interface MergeAttemptDetailsProps {
  application: MergeApplication;
  branchName: string;
  changes: SchemaChangeSummary[];
  onOpen: (schemaChangeId: string) => void;
}

/** Everything that the last merge stores, in the order it ran. */
function MergeAttemptDetails({
  application,
  branchName,
  changes,
  onOpen,
}: MergeAttemptDetailsProps) {
  const [isAllShown, setIsAllShown] = React.useState(false);
  const failedStep = getFailedStep(application);
  const steps = isAllShown
    ? application.steps.items
    : application.steps.items.slice(0, STEPS_SHOWN);
  const failedMigrations = failedStep ? getNotAppliedMigrations(failedStep.migrations.items) : [];
  const failedStepErrors = failedStep
    ? getUnrepeatedErrors([failedStep.error], getMigrationErrors(failedStep.migrations.items))
    : [];
  const failedValidations = application.final_validations.items.filter(isFailedValidation);

  return (
    <div className="flex min-w-0 flex-col gap-4 text-sm">
      <div className="flex flex-col gap-1.5">
        {getUnrepeatedErrors(
          [application.error],
          application.steps.items.flatMap((step) => [
            step.error,
            ...getMigrationErrors(step.migrations.items),
          ])
        ).map((error) => (
          <AttemptError key={error}>{error}</AttemptError>
        ))}
        {getMergeAttemptPlace(application) === "BEFORE_FIRST_WRITE" && (
          <span className="text-foreground-muted text-xs">
            The merge stopped before it wrote anything, so it keeps the number of failing objects in
            its error, not the objects.
          </span>
        )}
      </div>

      {application.steps.count > 0 && (
        <section aria-labelledby="merge-attempt-steps" className="flex flex-col gap-1.5">
          <h3 id="merge-attempt-steps" className="font-medium">
            {pluralize(application.steps.count, "schema change")} of the merge:{" "}
            <span className="font-normal text-foreground-muted">
              {countStepsByStatus(application)
                .map(
                  ({ status, count }) =>
                    `${formatNumberDisplay(count)} ${formatEnumValue(status).toLowerCase()}`
                )
                .join(" · ")}
            </span>
          </h3>
          <ol className="flex flex-col divide-y rounded-md border">
            {steps.map((step) => {
              const version = step.schema_change?.version ?? null;
              const listed =
                step.schema_change?.branch === branchName
                  ? changes.find(({ id }) => id === step.schema_change?.id)
                  : undefined;
              return (
                <li key={step.id} className="flex min-w-0 flex-col gap-1.5 px-3 py-1.5">
                  <span className="flex min-w-0 items-center gap-2">
                    {version !== null && (
                      <span className="shrink-0 font-mono text-xs tabular-nums">
                        {formatSchemaChangeVersion(version)}
                      </span>
                    )}
                    {listed ? (
                      <button
                        type="button"
                        onClick={() => onOpen(listed.id)}
                        className="min-w-0 grow truncate text-left text-xs hover:underline"
                      >
                        {getSchemaChangeTitle(listed)}
                      </button>
                    ) : step.schema_change && step.schema_change.branch !== branchName ? (
                      <OtherBranchStepLink
                        summary={step.summary}
                        schemaChangeId={step.schema_change.id}
                        branchName={step.schema_change.branch}
                      />
                    ) : (
                      <span className="min-w-0 grow truncate text-xs">{step.summary}</span>
                    )}
                    <AttemptStatusText status={step.status} className="shrink-0" />
                  </span>
                  {step.left_out_operations.length > 0 && (
                    <LeftOutOperations leftOut={step.left_out_operations} />
                  )}
                </li>
              );
            })}
          </ol>
          {application.steps.items.length > STEPS_SHOWN && (
            <Button
              variant="ghost"
              size="xs"
              className="self-start"
              onPress={() => setIsAllShown(!isAllShown)}
            >
              {isAllShown
                ? "Show fewer"
                : `Show the other ${formatNumberDisplay(application.steps.items.length - STEPS_SHOWN)}`}
            </Button>
          )}
        </section>
      )}

      {failedStep && (failedMigrations.length > 0 || failedStepErrors.length > 0) && (
        <section aria-labelledby="merge-attempt-failed" className="flex flex-col gap-1.5">
          <h3 id="merge-attempt-failed" className="font-medium">
            The schema change that failed
            {failedStep.schema_change?.version != null &&
              `: ${formatSchemaChangeVersion(failedStep.schema_change.version)}`}
          </h3>
          {failedStepErrors.map((error) => (
            <AttemptError key={error}>{error}</AttemptError>
          ))}
          {failedMigrations.length > 0 && <NotAppliedMigrations migrations={failedMigrations} />}
        </section>
      )}

      {failedValidations.length > 0 && (
        <section aria-labelledby="merge-attempt-final" className="flex flex-col gap-2">
          <h3 id="merge-attempt-final" className="font-medium">
            Final check of the merge: {pluralize(failedValidations.length, "failed validation")}
          </h3>
          <ul className="flex flex-col gap-3">
            {failedValidations.map((validation) => (
              <FinalValidation
                key={validation.id}
                validation={validation}
                branchName={branchName}
              />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

interface BandMergeAttemptProps {
  branchName: string;
  mainBranchName: string;
  /** Whether the band already shows why the merge would be refused, which then says that a schema is staged. */
  isRefusalShown: boolean;
}

/** Under the band against the default branch: the lock while a schema is staged, then the last merge that did not change it, with its details in place. */
export function BandMergeAttempt({
  branchName,
  mainBranchName,
  isRefusalShown,
}: BandMergeAttemptProps) {
  const [isOpen, setIsOpen] = React.useState(false);
  const detailsId = React.useId();
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const lastMerge = useGetMergeApplication({ branchName }, { enabled: true });
  const stagedQuery = useGetStagedSchemaChange({ branchName }, { enabled: true });
  const changes = useLoadedSchemaChanges();
  const application = lastMerge.data;
  const staged = stagedQuery.data;

  const loadErrors = (
    <>
      {stagedQuery.error && (
        <SchemaChangeLoadFailed
          className="pt-1"
          message={`Could not load the staged schema of ${branchName}: ${stagedQuery.error.message}`}
          onRetry={stagedQuery.refetch}
        />
      )}
      {lastMerge.error && (
        <SchemaChangeLoadFailed
          className="pt-1"
          message={`Could not load the last merge into ${mainBranchName}: ${lastMerge.error.message}`}
          onRetry={lastMerge.refetch}
        />
      )}
    </>
  );
  const lockLine = staged && !isRefusalShown && (
    <p className="flex items-center gap-1.5 pt-1 text-sm">
      <Icon icon="mdi:lock-outline" aria-hidden="true" className="size-4 shrink-0 text-info" />
      Merging is not available while a schema is staged on this branch. Apply or discard it first.
    </p>
  );
  if (!isMergeAttemptShown(application)) {
    return (
      <>
        {lockLine}
        {loadErrors}
      </>
    );
  }

  return (
    <>
      {lockLine}
      {loadErrors}
      <div className="flex flex-col gap-2 border-t pt-2">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
          <AttemptStatusText
            status={application.status}
            className="min-w-0 grow basis-72 font-medium text-sm"
          >
            {getMergeAttemptSentence(application, mainBranchName)}
          </AttemptStatusText>
          <span className="ml-auto inline-flex items-center gap-3">
            <EndedAt date={application.updated_at} />
            <Button
              variant="ghost"
              size="xs"
              aria-expanded={isOpen}
              aria-controls={detailsId}
              onPress={() => setIsOpen(!isOpen)}
            >
              <Icon icon={isOpen ? "mdi:chevron-up" : "mdi:chevron-down"} aria-hidden="true" />
              {isOpen ? "Hide the details" : "View the details"}
            </Button>
          </span>
        </div>
        {isOpen && (
          <div id={detailsId} className="pb-1 pl-5">
            <MergeAttemptDetails
              application={application}
              branchName={branchName}
              changes={changes}
              onOpen={setSelectedId}
            />
          </div>
        )}
      </div>
    </>
  );
}

function FailedMigrationLines({ migrations }: { migrations: SchemaChangeMigration[] }) {
  return migrations.map((migration) => (
    <span key={migration.id} className="flex flex-col gap-0.5">
      <span>
        <span className="text-danger">{migration.migration_name} failed</span>{" "}
        <span className="wrap-anywhere font-mono text-foreground-muted text-xs">
          {migration.path}
        </span>
      </span>
      {migration.errors.map((error) => (
        <span key={error} className="break-words">
          {error}
        </span>
      ))}
    </span>
  ));
}

/** A row of the card of a revision: what the last merge into the default branch did with it, and why. */
export function MergeAttemptSummaryRow({ change }: { change: SchemaChangeDetail }) {
  const defaultBranch = useDefaultBranch();
  const isMergeable = !!defaultBranch && change.branch !== defaultBranch.name;
  const {
    data: application,
    error,
    refetch,
  } = useGetMergeApplication({ branchName: change.branch }, { enabled: isMergeable });
  if (!isMergeable) return null;
  if (error) {
    return (
      <SummaryRow icon="mdi:source-merge" iconClassName="text-foreground-muted">
        <SchemaChangeLoadFailed
          message={`Could not load the last merge into ${defaultBranch.name}: ${error.message}`}
          onRetry={refetch}
        />
      </SummaryRow>
    );
  }
  if (!isMergeAttemptShown(application)) return null;

  const step = findRevisionMergeStep(application, change.id);
  if (!step) return null;

  const { icon, tone } = getStatusLook(step.status);
  const { title, reason } = getMergeStepRowText(step.status, defaultBranch.name);
  const failedMigrations = step.migrations.items.filter(({ status }) => status === "FAILED");
  const stepErrors = getUnrepeatedErrors([step.error], getMigrationErrors(failedMigrations));

  return (
    <SummaryRow icon={icon} iconClassName={STATUS_TONE_TEXT[tone]}>
      <div className="flex min-w-0 grow basis-72 flex-col gap-0.5">
        <span className={classNames("font-semibold", STATUS_TONE_TEXT[tone])}>{title}</span>
        {reason && <span className="text-foreground-muted">{reason}</span>}
        {stepErrors.map((error) => (
          <span key={error} className="break-words text-danger">
            {error}
          </span>
        ))}
        <FailedMigrationLines migrations={failedMigrations} />
        <EndedAt date={application.updated_at} />
      </div>
    </SummaryRow>
  );
}
