import { Button, Modal } from "@infrahub/ui";
import { useState } from "react";

import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { formatNumberDisplay } from "@/shared/utils/number";
import { pluralize } from "@/shared/utils/string";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import type { MergeApplication } from "@/entities/schema-changes/domain/model/merge-application";
import type {
  SchemaChangeDetail,
  SchemaChangeSummary,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  getMigrationErrors,
  getUnrepeatedErrors,
} from "@/entities/schema-changes/domain/rules/attempt-errors";
import {
  countFinalCheckFailingObjects,
  countStepsByStatus,
  findRevisionMergeStep,
  getFailedStep,
  getMergeAttemptPlace,
  getNotAppliedMigrations,
  isMergeAttemptShown,
} from "@/entities/schema-changes/domain/rules/merge-application";
import {
  formatSchemaChangeVersion,
  getLoadedSchemaChanges,
  getSchemaChangeTitle,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import { isFailedValidation } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import {
  getMergeAttemptVerb,
  MERGE_ATTEMPT_PLACE_WORDS,
} from "@/entities/schema-changes/ui/attempt.view";
import {
  AttemptError,
  AttemptStatusText,
  NotAppliedMigrations,
} from "@/entities/schema-changes/ui/attempt-parts";
import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import { useGetMergeApplication } from "@/entities/schema-changes/ui/queries/get-merge-application.query";
import { useGetSchemaChanges } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { getMigrationLabel } from "@/entities/schema-changes/ui/schema-change.view";
import { SummaryRow } from "@/entities/schema-changes/ui/schema-change-summary-parts";

const STEPS_SHOWN = 8;
const NODES_SHOWN = 10;

/** "Last merge rolled back on <date>, in the final check: 3 objects failed", with the start in other words when given. */
function MergeAttemptWords({ application, lead }: { application: MergeApplication; lead: string }) {
  const place = getMergeAttemptPlace(application);
  const failedStep = getFailedStep(application);
  let after = "";
  if (place === "FINAL_CHECK") {
    after = `, in the final check: ${pluralize(countFinalCheckFailingObjects(application), "object")} failed`;
  } else if (place === "MIGRATION" && failedStep?.schema_change?.version != null) {
    after = `, in a migration of ${formatSchemaChangeVersion(failedStep.schema_change.version)}`;
  } else if (place) {
    after = `, ${MERGE_ATTEMPT_PLACE_WORDS[place]}`;
  }

  return (
    <span>
      {lead} {getMergeAttemptVerb(application.status)} on{" "}
      <DateDisplay date={application.at} fullTimestamp containerClassName="inline" />
      {after}
    </span>
  );
}

function FinalValidation({
  validation,
  branchName,
}: {
  validation: SchemaChangeValidation;
  branchName: string;
}) {
  const [shown, setShown] = useState(NODES_SHOWN);
  const nodes = validation.failing_nodes.items;
  const isFailed = isFailedValidation(validation);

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
      {isFailed && validation.failing_nodes.hidden_count > 0 && (
        <span className="text-foreground-muted text-xs">
          {pluralize(validation.failing_nodes.hidden_count, "object")} you cannot view.
        </span>
      )}
      {nodes.length > 0 && (
        <>
          <ul
            aria-label={`Failing objects of ${getMigrationLabel(validation.constraint_name)} on ${branchName}`}
            className="flex flex-col divide-y rounded-md border text-xs"
          >
            {nodes.slice(0, shown).map((node) => (
              <li key={node.id} className="flex min-w-0 flex-wrap items-center gap-x-3 px-3 py-1.5">
                <span className="font-mono">{node.display_label ?? node.id}</span>
                {node.kind && <span className="text-foreground-muted">{node.kind}</span>}
                {node.detail && <span className="font-mono text-danger">{node.detail}</span>}
              </li>
            ))}
          </ul>
          {nodes.length > shown && (
            <Button
              variant="ghost"
              size="xs"
              className="self-start"
              onPress={() => setShown(shown + NODES_SHOWN)}
            >
              Show {formatNumberDisplay(Math.min(NODES_SHOWN, nodes.length - shown))} more of{" "}
              {formatNumberDisplay(nodes.length - shown)}
            </Button>
          )}
        </>
      )}
    </li>
  );
}

interface MergeAttemptDetailsProps {
  application: MergeApplication;
  branchName: string;
  changes: SchemaChangeSummary[];
  onOpen: (schemaChangeId: string) => void;
}

/** Everything that the last merge stores, in the order it ran. */
export function MergeAttemptDetails({
  application,
  branchName,
  changes,
  onOpen,
}: MergeAttemptDetailsProps) {
  const [isAllShown, setIsAllShown] = useState(false);
  const place = getMergeAttemptPlace(application);
  const failedStep = getFailedStep(application);
  const steps = isAllShown
    ? application.steps.items
    : application.steps.items.slice(0, STEPS_SHOWN);
  const failedMigrations = failedStep ? getNotAppliedMigrations(failedStep.migrations.items) : [];
  const failedStepErrors = failedStep
    ? getUnrepeatedErrors([failedStep.error], getMigrationErrors(failedStep.migrations.items))
    : [];
  const findListed = (version: number | null, id: string | undefined) =>
    changes.find((change) => change.id === id || (version !== null && change.version === version));

  return (
    <div className="flex min-w-0 flex-col gap-4 text-sm">
      <div className="flex flex-col gap-1.5">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
          <AttemptStatusText status={application.status} prefix="Merge" className="text-sm" />
          {place && (
            <span className="text-foreground-muted text-xs">
              {MERGE_ATTEMPT_PLACE_WORDS[place]}
            </span>
          )}
          <DateDisplay
            date={application.at}
            fullTimestamp
            className="text-foreground-muted text-xs"
          />
        </span>
        {getUnrepeatedErrors(
          [application.error],
          application.steps.items.flatMap((step) => [
            step.error,
            ...getMigrationErrors(step.migrations.items),
          ])
        ).map((error) => (
          <AttemptError key={error}>{error}</AttemptError>
        ))}
        {place === "BEFORE_FIRST_WRITE" && (
          <span className="text-foreground-muted text-xs">
            Infrahub does not store the failing objects of a merge refused before its first write.
          </span>
        )}
      </div>

      {application.steps.count > 0 && (
        <section aria-labelledby="merge-attempt-steps" className="flex flex-col gap-1.5">
          <h3 id="merge-attempt-steps" className="font-medium">
            {pluralize(application.steps.count, "step")}:{" "}
            <span className="font-normal text-foreground-muted">
              {countStepsByStatus(application)
                .map(
                  ({ status, count }) =>
                    `${formatNumberDisplay(count)} ${status.toLowerCase().replace("_", " ")}`
                )
                .join(" · ")}
            </span>
          </h3>
          <ol className="flex flex-col divide-y rounded-md border">
            {steps.map((step) => {
              const version = step.schema_change?.version ?? null;
              const listed =
                step.schema_change?.branch === branchName
                  ? findListed(version, step.schema_change?.id)
                  : undefined;
              const title = listed ? getSchemaChangeTitle(listed) : step.summary;
              return (
                <li key={step.id} className="flex min-w-0 items-center gap-2 px-3 py-1.5">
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
                      {title}
                    </button>
                  ) : (
                    <span className="min-w-0 grow truncate text-xs">
                      {title}
                      {step.schema_change && step.schema_change.branch !== branchName && (
                        <span className="text-foreground-muted">
                          {" "}
                          · {step.schema_change.branch}
                        </span>
                      )}
                    </span>
                  )}
                  <AttemptStatusText status={step.status} className="shrink-0" />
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
            The step that failed
            {failedStep.schema_change?.version != null &&
              `: ${formatSchemaChangeVersion(failedStep.schema_change.version)}`}
          </h3>
          {failedStepErrors.map((error) => (
            <AttemptError key={error}>{error}</AttemptError>
          ))}
          {failedMigrations.length > 0 && <NotAppliedMigrations migrations={failedMigrations} />}
        </section>
      )}

      {application.final_validations.count > 0 && (
        <section aria-labelledby="merge-attempt-final" className="flex flex-col gap-2">
          <h3 id="merge-attempt-final" className="font-medium">
            Final check: {pluralize(application.final_validations.count, "validation")}
          </h3>
          <ul className="flex flex-col gap-3">
            {application.final_validations.items.map((validation) => (
              <FinalValidation
                key={validation.id}
                validation={validation}
                branchName={application.branch}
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
  includeStaged: boolean;
}

/** Under the band against the default branch: the last merge that did not change it, with its details in a dialog. */
export function BandMergeAttempt({
  branchName,
  mainBranchName,
  includeStaged,
}: BandMergeAttemptProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const { data: application } = useGetMergeApplication({ branchName }, { enabled: true });
  const { data: staged } = useGetStagedSchemaChange({ branchName }, { enabled: true });
  const history = useGetSchemaChanges({ branchName, includeStaged });

  if (staged) {
    return (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 text-sm">
        <span className="inline-flex min-w-0 items-center gap-1.5">
          <Icon
            icon="mdi:lock-outline"
            aria-hidden="true"
            className="size-4 shrink-0 text-warning-strong"
          />
          Merging is not available while a schema is staged on this branch. Apply or discard it
          first.
        </span>
        {/* The proposed change does not list the staged schema, so it has nothing to open. */}
        {includeStaged && (
          <Button
            variant="outline"
            size="xs"
            className="ml-auto"
            onPress={() => setSelectedId(staged.id)}
          >
            View the staged schema
          </Button>
        )}
      </div>
    );
  }
  if (!isMergeAttemptShown(application)) return null;

  const changes = history.data ? getLoadedSchemaChanges(history.data.pages) : [];
  const open = (schemaChangeId: string) => {
    setIsOpen(false);
    setSelectedId(schemaChangeId);
  };

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 text-sm">
      <AttemptStatusText status={application.status} className="min-w-0 text-sm">
        <MergeAttemptWords application={application} lead="Last merge" />
      </AttemptStatusText>
      <Button variant="outline" size="xs" className="ml-auto" onPress={() => setIsOpen(true)}>
        View the merge attempt
      </Button>
      <Modal
        isOpen={isOpen}
        onOpenChange={setIsOpen}
        aria-label={`The last merge into ${mainBranchName}`}
        className="w-2xl max-w-full"
      >
        <div className="flex flex-col gap-3 p-4">
          <div className="flex items-center justify-between gap-3">
            <h2 className="font-semibold text-base">The last merge into {mainBranchName}</h2>
            <Button variant="ghost" size="sm" onPress={() => setIsOpen(false)}>
              Close
            </Button>
          </div>
          <MergeAttemptDetails
            application={application}
            branchName={branchName}
            changes={changes}
            onOpen={open}
          />
        </div>
      </Modal>
    </div>
  );
}

/** A line of the summary of a revision: what the last merge into the default branch did with it. */
export function MergeAttemptSummaryRow({ change }: { change: SchemaChangeDetail }) {
  const defaultBranch = useDefaultBranch();
  const isMergeable = !!defaultBranch && change.branch !== defaultBranch.name;
  const { data: application } = useGetMergeApplication(
    { branchName: change.branch },
    { enabled: isMergeable }
  );
  if (!isMergeable || !isMergeAttemptShown(application)) return null;

  const step = findRevisionMergeStep(application, change, change.branch);
  if (!step) return null;

  return (
    <SummaryRow icon="mdi:history">
      <AttemptStatusText status={step.status} prefix="Last merge:" className="text-sm" />
      <span className="text-foreground-muted">
        <MergeAttemptWords application={application} lead="the merge" />
      </span>
    </SummaryRow>
  );
}
