import { Button, Tooltip } from "@infrahub/ui";
import { useQueryClient } from "@tanstack/react-query";
import { type ReactElement, type ReactNode, useEffect, useState } from "react";
import { toast } from "react-toastify";

import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { ModalConfirm } from "@/shared/components/modals/modal-confirm";
import { ModalDanger } from "@/shared/components/modals/modal-danger";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { pluralize } from "@/shared/utils/string";

import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import type { StagedState } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { useCanManageStagedSchema } from "@/entities/schema-changes/ui/hooks/use-can-manage-staged-schema";
import { useApplyStagedSchemaChange } from "@/entities/schema-changes/ui/queries/apply-staged-schema-change.mutation";
import { useCalculateStagedSchemaChangeImpact } from "@/entities/schema-changes/ui/queries/calculate-staged-schema-change-impact.mutation";
import { useDiscardStagedSchemaChange } from "@/entities/schema-changes/ui/queries/discard-staged-schema-change.mutation";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS,
  STAGED_SCHEMA_CHANGE_START_TIMEOUT_MS,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

const APPLYING_REASON = "The staged schema is being applied.";

// Why Apply waits, for each state that does not allow it.
const APPLY_BLOCKED_REASON: Partial<Record<StagedState, string>> = {
  APPLYING: APPLYING_REASON,
  APPLY_FAILED: "Fix the cause of the failure, then recalculate the impact.",
  NOT_CALCULATED: "Recalculate the impact first.",
  CALCULATING: "Available when the impact is calculated.",
  IMPACT_FAILED: "Recalculate the impact first.",
  INVALID:
    "The staged schema is invalid: discard it, stage the schema file again, or recalculate once every operation fits.",
  OUT_OF_DATE: "Recalculate the impact first.",
  WOULD_FAIL: "Fix the objects that would fail, then recalculate the impact.",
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
function WithReason({ reason, children }: { reason: string | null; children: ReactElement }) {
  return reason ? <Tooltip message={reason}>{children}</Tooltip> : children;
}

/** A button's words, shortened when the card is too narrow for the three buttons on one line. */
function Words({ full, short }: { full: string; short: string }) {
  return (
    <>
      <span className="@xl:inline hidden">{full}</span>
      <span className="@xl:hidden">{short}</span>
    </>
  );
}

function notify(type: ALERT_TYPES, message: string) {
  toast(<Alert type={type} message={message} />, {
    toastId: type === ALERT_TYPES.ERROR ? "alert-error" : "alert-success",
  });
}

function DiscardDescription({ change }: { change: SchemaChangeDetail }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-foreground">Infrahub deletes, and keeps no record of:</p>
      <ul className="list-disc pl-5">
        <li>the staged schema, with its {pluralize(change.operation_count, "operation")};</li>
        <li>
          its impact
          {change.impact && (
            <>
              , calculated{" "}
              <DateDisplay
                date={change.impact.calculated_at}
                fullTimestamp
                containerClassName="inline-flex"
              />
            </>
          )}
          .
        </li>
      </ul>
      <p>
        The schema and data of <span className="wrap-anywhere font-mono">{change.branch}</span> do
        not change. To stage it again, send the schema file to{" "}
        <code className="whitespace-nowrap font-mono">POST /api/schema/stage</code>.
      </p>
    </div>
  );
}

function getProgressMark(change: SchemaChangeDetail, state: StagedState): string {
  return `${state} ${change.impact?.calculated_at ?? ""}`;
}

/** Reads the staged schema change again until the task that a request started has changed it. */
function useRefreshUntilStarted(mark: string) {
  const queryClient = useQueryClient();
  const [requestedFrom, setRequestedFrom] = useState<string | null>(null);
  const isWaiting = requestedFrom !== null && requestedFrom === mark;

  useEffect(() => {
    if (!isWaiting) return;
    const refresh = setInterval(
      () => queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.all }),
      STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS
    );
    const giveUp = setTimeout(() => setRequestedFrom(null), STAGED_SCHEMA_CHANGE_START_TIMEOUT_MS);
    return () => {
      clearInterval(refresh);
      clearTimeout(giveUp);
    };
  }, [isWaiting, queryClient]);

  return () => setRequestedFrom(mark);
}

interface RecalculateImpactButtonProps {
  change: SchemaChangeDetail;
  state: StagedState;
  variant: "primary" | "outline";
  size: "xs" | "sm";
  children: ReactNode;
}

/** Starts a new calculation of the impact, then reads the staged schema change until it starts. */
export function RecalculateImpactButton({
  change,
  state,
  variant,
  size,
  children,
}: RecalculateImpactButtonProps) {
  const { denial } = useCanManageStagedSchema(change.branch);
  const recalculate = useCalculateStagedSchemaChangeImpact();
  const waitForStart = useRefreshUntilStarted(getProgressMark(change, state));
  const reason = denial ?? RECALCULATE_BLOCKED_REASON[state] ?? null;

  const onRecalculate = () =>
    recalculate.mutate(
      { branchName: change.branch },
      {
        onSuccess: () => {
          waitForStart();
          notify(ALERT_TYPES.SUCCESS, "Calculating the impact again");
        },
        onError: (error) =>
          notify(ALERT_TYPES.ERROR, `Could not recalculate the impact: ${error.message}`),
      }
    );

  return (
    <WithReason reason={reason}>
      <Button
        size={size}
        variant={variant}
        className="shrink-0"
        isDisabledAndFocusable={reason !== null}
        isPending={recalculate.isPending}
        onPress={onRecalculate}
      >
        <Icon icon="mdi:reload" aria-hidden="true" />
        {children}
      </Button>
    </WithReason>
  );
}

interface StagedSchemaChangeActionsProps {
  change: SchemaChangeDetail;
  state: StagedState;
  /** Called once the staged schema change is discarded, so the page leaves it. */
  onDiscarded: () => void;
}

/** Apply, Recalculate impact and Discard on one line; an unavailable one says why in its tooltip. */
export function StagedSchemaChangeActions({
  change,
  state,
  onDiscarded,
}: StagedSchemaChangeActionsProps) {
  const [confirm, setConfirm] = useState<"apply" | "discard" | null>(null);
  const { denial } = useCanManageStagedSchema(change.branch);
  const apply = useApplyStagedSchemaChange();
  const discard = useDiscardStagedSchemaChange({
    onDiscarded: () => {
      setConfirm(null);
      notify(ALERT_TYPES.SUCCESS, "The staged schema was discarded");
      onDiscarded();
    },
  });
  const location = { branchName: change.branch, schemaChangeId: change.id };
  const waitForStart = useRefreshUntilStarted(getProgressMark(change, state));

  const applyReason = denial ?? APPLY_BLOCKED_REASON[state] ?? null;
  const discardReason = denial ?? DISCARD_BLOCKED_REASON[state] ?? null;

  const onApply = () =>
    apply.mutate(location, {
      onSuccess: () => {
        setConfirm(null);
        waitForStart();
        notify(ALERT_TYPES.SUCCESS, `Applying the staged schema to ${change.branch}`);
      },
      onError: (error) => {
        setConfirm(null);
        notify(ALERT_TYPES.ERROR, `Could not apply the staged schema: ${error.message}`);
      },
    });

  const onDiscard = () =>
    discard.mutate(location, {
      onError: (error) => {
        setConfirm(null);
        notify(ALERT_TYPES.ERROR, `Could not discard the staged schema: ${error.message}`);
      },
    });

  return (
    <div className="@container flex flex-wrap items-center gap-2 border-t px-4 py-3 sm:px-5">
      <WithReason reason={applyReason}>
        <Button
          size="sm"
          isDisabledAndFocusable={applyReason !== null}
          onPress={() => setConfirm("apply")}
        >
          <Icon icon="mdi:check" aria-hidden="true" />
          {state === "APPLY_FAILED" ? (
            "Apply again"
          ) : (
            <Words full="Apply to the branch" short="Apply" />
          )}
        </Button>
      </WithReason>
      <RecalculateImpactButton
        change={change}
        state={state}
        size="sm"
        variant={RECALCULATE_FIRST.has(state) ? "primary" : "outline"}
      >
        <Words full="Recalculate impact" short="Recalculate" />
      </RecalculateImpactButton>
      {/* Last, apart and in the danger outline, as the app's delete buttons, because it cannot be undone. */}
      <WithReason reason={discardReason}>
        <Button
          size="sm"
          variant="danger-outline"
          className="ml-2"
          isDisabledAndFocusable={discardReason !== null}
          onPress={() => setConfirm("discard")}
        >
          <Icon icon="mdi:trash-can-outline" aria-hidden="true" />
          <Words full="Discard staged schema" short="Discard" />
        </Button>
      </WithReason>

      <ModalConfirm
        isOpen={confirm === "apply"}
        onOpenChange={(isOpen) => !isOpen && setConfirm(null)}
        title={`Apply the staged schema to ${change.branch}?`}
        description="Infrahub calculates the impact again, then runs the migrations. If a migration fails, Infrahub rolls the whole apply back and the schema stays staged."
        confirmLabel="Apply"
        isLoading={apply.isPending}
        onConfirm={onApply}
      />
      <ModalDanger
        isOpen={confirm === "discard"}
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
