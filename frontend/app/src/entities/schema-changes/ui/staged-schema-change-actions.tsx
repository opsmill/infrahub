import { Button, Tooltip } from "@infrahub/ui";
import React from "react";
import { toast } from "react-toastify";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { ModalConfirm } from "@/shared/components/modals/modal-confirm";
import { ModalDanger } from "@/shared/components/modals/modal-danger";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";
import { pluralize } from "@/shared/utils/string";

import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import type { StagedState } from "@/entities/schema-changes/domain/model/staged-schema-change";
import {
  getApplySteps,
  getStagedProgressMark,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { useCanManageStagedSchema } from "@/entities/schema-changes/ui/hooks/use-can-manage-staged-schema";
import { useRefreshUntilStarted } from "@/entities/schema-changes/ui/hooks/use-refresh-until-started";
import { useApplyStagedSchemaChange } from "@/entities/schema-changes/ui/queries/apply-staged-schema-change.mutation";
import { useCalculateStagedSchemaChangeImpact } from "@/entities/schema-changes/ui/queries/calculate-staged-schema-change-impact.mutation";
import { useDiscardStagedSchemaChange } from "@/entities/schema-changes/ui/queries/discard-staged-schema-change.mutation";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS,
  STAGED_SCHEMA_CHANGE_START_TIMEOUT_MS,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { INVALID_STAGED_SCHEMA_ADVICE } from "@/entities/schema-changes/ui/schema-change.view";
import { getTaskDetailsUrl } from "@/entities/tasks/ui/routing/task-urls";

const APPLYING_REASON = "The staged schema is being applied.";

// Why Apply waits, for each state that does not allow it.
const APPLY_BLOCKED_REASON: Partial<Record<StagedState, string>> = {
  APPLYING: APPLYING_REASON,
  APPLY_FAILED: "Fix the cause of the failure, then recalculate the impact.",
  NOT_CALCULATED: "Calculate the impact first.",
  CALCULATING: "Available when the impact is calculated.",
  IMPACT_FAILED: "Recalculate the impact first.",
  INVALID: INVALID_STAGED_SCHEMA_ADVICE,
  OUT_OF_DATE: "Recalculate the impact first.",
  WOULD_FAIL: "Resolve the issues below, then recalculate the impact.",
};

// A calculation whose task stopped leaves the impact running, so the user can always start one again.
const RECALCULATE_BLOCKED_REASON: Partial<Record<StagedState, string>> = {
  APPLYING: APPLYING_REASON,
};

const DISCARD_BLOCKED_REASON: Partial<Record<StagedState, string>> = {
  APPLYING: APPLYING_REASON,
};

// The states in which Recalculate impact is the next step, so it takes the primary look.
const RECALCULATE_FIRST: ReadonlySet<StagedState> = new Set([
  "NOT_CALCULATED",
  "IMPACT_FAILED",
  "OUT_OF_DATE",
]);

/** A button that stays focusable when it is unavailable, so its tooltip can say why. */
function WithReason({ reason, children }: { reason: string | null; children: React.ReactElement }) {
  return reason ? <Tooltip message={reason}>{children}</Tooltip> : children;
}

/** A button's words, shortened when the card is too narrow for the three buttons on one line. */
function Words({ full, short }: { full: string; short: string }) {
  return (
    <>
      <span className="hidden @xl:inline">{full}</span>
      <span className="@max-[8rem]:sr-only @xl:hidden">{short}</span>
    </>
  );
}

function notify(type: ALERT_TYPES, message: React.ReactNode) {
  toast(<Alert type={type} message={message} />, {
    toastId: type === ALERT_TYPES.ERROR ? "alert-error" : "alert-success",
  });
}

function DiscardDescription({ change }: { change: SchemaChangeDetail }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-foreground">Discarding permanently deletes the following items.</p>
      <ul className="list-disc pl-5">
        <li>The staged schema and its {pluralize(change.operation_count, "operation")}</li>
        {change.impact && (
          <li>
            The impact
            {change.impact.status === SchemaChangeImpactStatus.DONE && (
              <>
                , calculated{" "}
                <DateDisplay
                  date={change.impact.calculated_at}
                  fullTimestamp
                  containerClassName="inline-flex"
                />
              </>
            )}
          </li>
        )}
        {change.steps.count > 0 && (
          <li>The history of failed or refused attempts to apply the staged schema</li>
        )}
      </ul>
      <p>
        The schema and data on <span className="font-mono wrap-anywhere">{change.branch}</span> stay
        unchanged. To stage the schema again, use{" "}
        <code className="font-mono">infrahubctl schema load --stage</code> with the same files and
        branch.
      </p>
    </div>
  );
}

/** Reads the staged schema change again until the task that a request started has changed it. */
function useRefreshStagedUntilStarted(change: SchemaChangeDetail, state: StagedState) {
  return useRefreshUntilStarted({
    mark: getStagedProgressMark(change, state),
    queryKey: schemaChangesQueryKeys.detail({
      branchName: change.branch,
      schemaChangeId: change.id,
    }),
    intervalMs: STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS,
    timeoutMs: STAGED_SCHEMA_CHANGE_START_TIMEOUT_MS,
  });
}

interface StagedSchemaChangeActionsProps {
  change: SchemaChangeDetail;
  state: StagedState;
}

/** Apply, Recalculate impact and Discard on one line; an unavailable one says why in its tooltip. */
export function StagedSchemaChangeActions({ change, state }: StagedSchemaChangeActionsProps) {
  const [stoppedRunId, setStoppedRunId] = React.useState<string>();
  const [confirm, setConfirm] = React.useState<{
    action: "apply" | "discard";
    mark: string;
  } | null>(null);
  const mark = getStagedProgressMark(change, state);
  const { denial, writeDenial } = useCanManageStagedSchema(change.branch);
  const location = { branchName: change.branch, schemaChangeId: change.id };
  const { waitForStart: waitForApply } = useRefreshStagedUntilStarted(change, state);
  const taskLink = (taskId: string) => <Link to={getTaskDetailsUrl(taskId)}>View task</Link>;
  const apply = useApplyStagedSchemaChange(
    location,
    (taskId) => {
      setConfirm(null);
      waitForApply();
      notify(
        ALERT_TYPES.INFO,
        <>
          <span>Applying the staged schema to {change.branch}</span> {taskId && taskLink(taskId)}
        </>
      );
    },
    (taskId, failed, stoppedId) => {
      setStoppedRunId(stoppedId);
      notify(
        ALERT_TYPES.ERROR,
        <>
          {failed
            ? `The schema apply task on ${change.branch} did not complete successfully.`
            : `Could not confirm the result of applying the schema to ${change.branch}.`}{" "}
          {taskLink(taskId)}
        </>
      );
    }
  );
  const blocked = denial ?? (apply.isApplying ? "The staged schema is being applied." : null);
  const recalculate = useCalculateStagedSchemaChangeImpact();
  const discard = useDiscardStagedSchemaChange({
    onDiscarded: () => {
      setConfirm(null);
      notify(ALERT_TYPES.SUCCESS, "The staged schema was discarded");
    },
  });
  const { waitForStart: waitForCalculation, isWaiting: isWaitingForCalculation } =
    useRefreshStagedUntilStarted(change, state);
  const recalculateReason = blocked ?? writeDenial ?? RECALCULATE_BLOCKED_REASON[state] ?? null;
  const firstCalculation = state === "NOT_CALCULATED";
  const onRecalculate = () =>
    recalculate.mutate(
      { branchName: change.branch },
      {
        onSuccess: () => {
          waitForCalculation();
          notify(
            ALERT_TYPES.SUCCESS,
            firstCalculation ? "Calculating the impact" : "Recalculating the impact"
          );
        },
        onError: (error) =>
          notify(
            ALERT_TYPES.ERROR,
            `Could not ${firstCalculation ? "calculate" : "recalculate"} the impact: ${error.message}`
          ),
      }
    );

  const applyReason = blocked ?? writeDenial ?? APPLY_BLOCKED_REASON[state] ?? null;
  const discardReason = blocked ?? DISCARD_BLOCKED_REASON[state] ?? null;

  if (
    confirm &&
    !apply.isApplying &&
    !discard.isPending &&
    (confirm.mark !== mark || (confirm.action === "apply" ? applyReason : discardReason))
  ) {
    setConfirm(null);
  }

  const onApply = () => {
    if (applyReason) return;
    apply.mutate(location, {
      onError: (error) => {
        setConfirm(null);
        notify(ALERT_TYPES.ERROR, `Could not apply the staged schema: ${error.message}`);
      },
    });
  };

  const onDiscard = () => {
    if (discardReason) return;
    discard.mutate(location, {
      onError: (error) => {
        setConfirm(null);
        notify(ALERT_TYPES.ERROR, `Could not discard the staged schema: ${error.message}`);
      },
    });
  };

  return (
    <div className="@container flex flex-wrap items-center gap-3 border-t px-4 py-3 sm:px-5">
      {stoppedRunId &&
        state === "APPLYING" &&
        getApplySteps(change).at(-1)?.id === stoppedRunId && (
          <p role="alert" className="w-full text-sm text-warning">
            This apply may have stopped. Ask an administrator to confirm it has stopped before
            running <code className="wrap-anywhere">infrahub recover apply {change.branch}</code>.
          </p>
        )}
      <WithReason reason={applyReason}>
        <Button
          size="sm"
          isDisabledAndFocusable={applyReason !== null}
          isPending={apply.isApplying}
          onPress={() => setConfirm({ action: "apply", mark })}
        >
          <Icon icon="mdi:check" aria-hidden="true" />
          {state === "APPLY_FAILED" ? (
            <span className="@max-[8rem]:sr-only">Apply again</span>
          ) : (
            <Words full="Apply to the branch" short="Apply" />
          )}
        </Button>
      </WithReason>
      <WithReason reason={recalculateReason}>
        <Button
          size="sm"
          variant={RECALCULATE_FIRST.has(state) ? "primary" : "outline"}
          className="shrink-0"
          isDisabledAndFocusable={recalculateReason !== null}
          isPending={recalculate.isPending || isWaitingForCalculation}
          onPress={onRecalculate}
        >
          <Icon icon="mdi:reload" aria-hidden="true" />
          {firstCalculation ? (
            <Words full="Calculate impact" short="Calculate" />
          ) : (
            <Words full="Recalculate impact" short="Recalculate" />
          )}
        </Button>
      </WithReason>
      <WithReason reason={discardReason}>
        <Button
          size="sm"
          variant="danger-outline"
          isDisabledAndFocusable={discardReason !== null}
          onPress={() => setConfirm({ action: "discard", mark })}
        >
          <Icon icon="mdi:trash-can-outline" aria-hidden="true" />
          <Words full="Discard staged schema" short="Discard" />
        </Button>
      </WithReason>

      <ModalConfirm
        isOpen={confirm?.action === "apply"}
        onOpenChange={(isOpen) => !isOpen && setConfirm(null)}
        title={`Apply the staged schema to ${change.branch}?`}
        description="Infrahub calculates the impact again, then runs the migrations. If a migration fails, Infrahub rolls the whole apply back and the schema stays staged."
        confirmLabel="Apply"
        isLoading={apply.isApplying}
        onConfirm={onApply}
      />
      <ModalDanger
        isOpen={confirm?.action === "discard"}
        onOpenChange={(isOpen) => !isOpen && setConfirm(null)}
        title="Discard the staged schema?"
        description={<DiscardDescription change={change} />}
        cancelLabel="Keep it staged"
        confirmLabel="Discard staged schema"
        isLoading={discard.isPending}
        onConfirm={onDiscard}
      />
    </div>
  );
}
