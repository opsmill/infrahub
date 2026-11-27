// PROTOTYPE design-jam artifact-check-retry
// Direction "At every level", rev 4: phase 1, which retries failed artifacts only, with the inputs #11724 adds
// (check_type ARTIFACT, retry_failed_only, validator_id, check_ids). Rev 3 is phase 2: every scope for every check type.

import {
  Button,
  type ButtonProps,
  Menu,
  MenuItem,
  MenuTrigger,
  Popover,
  Spinner,
  Tooltip,
} from "@infrahub/ui";
import { useState } from "react";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
import { PieChart } from "@/shared/components/display/pie-chart";
import { CodeViewer } from "@/shared/components/editor/code/code-viewer";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import {
  type DatasetName,
  formatCount,
  isUnresolved,
  KIND_LABELS,
  type ProtoCheck,
  type ProtoValidator,
  type ValidatorKind,
} from "../fixtures-v2";
import { PageFrame } from "../page-frame-v1";
import {
  hasSteps,
  type Outcome,
  type RejectedTask,
  type SimulatedChecks,
  useSimulatedChecks,
} from "../use-simulated-checks-v3";

const PAGE_SIZE = 10;
const SIGNED_OUT = "Sign in to run checks";
const RUNNING = "Wait for this definition to finish";
const ARTIFACT: ValidatorKind = "CoreArtifactValidator";

const isArtifact = (v: ProtoValidator) => v.kind === ARTIFACT;
const isRunning = (v: ProtoValidator) => v.state !== "completed";
const failedOf = (v: ProtoValidator) => v.checks.filter(isUnresolved);
const runningOf = (v: ProtoValidator) => v.checks.filter((c) => c.conclusion === null);
const plural = (n: number, one: string, many: string) =>
  `${formatCount(n)} ${n === 1 ? one : many}`;
const firstLine = (message: string) => message.split("\n")[0] ?? "";
const nameOf = (v: ProtoValidator) => (isArtifact(v) ? (v.definition?.name ?? v.label) : v.label);
const typeOf = (kind: ValidatorKind) => KIND_LABELS[kind].toLowerCase();
const stepNoun = (v: ProtoValidator, n: number) =>
  isArtifact(v) ? plural(n, "artifact", "artifacts") : plural(n, "target", "targets");
const started = (message: string) => toast(<Alert type={ALERT_TYPES.SUCCESS} message={message} />);
const listOf = (items: string[]) =>
  items.length < 2 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;

/** Failed steps first, then the rest, as #11735 orders them. */
const failedFirst = (checks: ProtoCheck[]) => [
  ...checks.filter((c) => isUnresolved(c) || c.conclusion === null),
  ...checks.filter((c) => c.conclusion === "success"),
];

function GuardedButton({ reason, onPress, ...props }: ButtonProps & { reason?: string }) {
  const button = (
    <Button {...props} isDisabledAndFocusable={!!reason} onPress={reason ? undefined : onPress} />
  );
  return reason ? <Tooltip message={reason}>{button}</Tooltip> : button;
}

const pieData = (validators: ProtoValidator[]) => {
  const count = (fn: (v: ProtoValidator) => boolean) => validators.filter(fn).length;
  const success = count((v) => !isRunning(v) && v.conclusion === "success");
  const running = count(isRunning);
  const failure = count((v) => !isRunning(v) && v.conclusion === "failure");
  if (!success && !running && !failure) return [{ name: "Empty", value: 1 }];
  return [
    success && { name: "Success", value: success, className: "text-success-strong" },
    running && { name: "In progress", value: running, className: "text-warning-strong" },
    failure && { name: "Failure", value: failure, className: "text-danger-strong" },
  ].filter(Boolean);
};

function StateIcon({ validator }: { validator: ProtoValidator }) {
  if (isRunning(validator)) return <Spinner className="size-4 shrink-0" />;
  return validator.conclusion === "success" ? (
    <Icon icon="mdi:check-circle-outline" className="shrink-0 text-success-strong" />
  ) : (
    <Icon icon="mdi:warning" className="shrink-0 text-danger-strong" />
  );
}

function RejectionNotice({
  rejection,
  onDismiss,
}: {
  rejection: RejectedTask;
  onDismiss: () => void;
}) {
  return (
    <div
      role="status"
      className="mx-2 mb-2 flex items-start gap-2 rounded-md border border-warning-border bg-warning-surface/60 p-2 text-warning"
    >
      <Icon icon="mdi:alert-outline" className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1">
        <p className="font-semibold">The retry did not run.</p>
        <p className="break-words">{rejection.message}</p>
        <a href="#tasks" className="underline">
          View the failed task in Tasks
        </a>
      </div>
      <Button
        size="xs"
        shape="square"
        variant="ghost"
        aria-label="Dismiss this message"
        onPress={onDismiss}
      >
        <Icon icon="mdi:close" />
      </Button>
    </div>
  );
}

/**
 * One check type: today's retry per type, moved from a hover icon on the chart to a menu on its label.
 * Only the artifact menu adds "Retry failed artifacts"; the other types keep today's single action.
 */
function TypeMenu({
  kind,
  validators,
  sim,
}: {
  kind: ValidatorKind;
  validators: ProtoValidator[];
  sim: SimulatedChecks;
}) {
  const type = typeOf(kind);
  const failing = validators.filter((v) => !isRunning(v) && failedOf(v).length > 0);
  const allRunning = validators.every(isRunning);
  const disabled = !sim.isAuthenticated || allRunning ? ["retry", "run"] : [];
  return (
    <MenuTrigger>
      <Button size="xs" variant="ghost" aria-label={`Actions for the ${type} checks`}>
        {KIND_LABELS[kind]}
        <Icon icon="mdi:chevron-down" />
      </Button>
      <Popover placement="bottom">
        <Menu
          disabledKeys={disabled}
          onAction={(key) => {
            if (key === "retry") {
              sim.retryFailedOfKind(ARTIFACT);
              started("Retrying the failed artifacts");
            }
            if (key === "run") {
              sim.runKind(kind);
              started(`Running the ${type} checks again`);
            }
          }}
        >
          {kind === ARTIFACT && failing.length > 0 ? (
            <MenuItem id="retry" textValue="Retry failed artifacts">
              Retry failed artifacts
            </MenuItem>
          ) : null}
          <MenuItem id="run" textValue={`Run ${type} checks again`}>
            Run {type} checks again
          </MenuItem>
        </Menu>
      </Popover>
    </MenuTrigger>
  );
}

/** One step: "Retry" on a failed artifact; passed artifacts and other check types have no action yet. */
function CheckCard({
  check,
  retryable,
  reason,
  onRetry,
}: {
  check: ProtoCheck;
  retryable: boolean;
  reason?: string;
  onRetry: () => void;
}) {
  const [showMessage, setShowMessage] = useState(false);
  const failed = isUnresolved(check);
  const running = check.conclusion === null;
  return (
    <div
      className={classNames(
        "flex min-w-0 flex-col gap-1 rounded-md border border-l-4 bg-content-muted p-2",
        running ? "border-l-yellow-400" : failed ? "border-l-red-400" : "border-l-green-400"
      )}
    >
      <div className="flex min-h-7 items-center gap-2">
        {running ? (
          <Spinner className="size-4 shrink-0" />
        ) : failed ? (
          <Icon icon="mdi:warning" className="shrink-0 text-danger-strong" />
        ) : (
          <Icon icon="mdi:check-circle-outline" className="shrink-0 text-success-strong" />
        )}
        <span className="min-w-0 flex-1 truncate" title={check.name}>
          {check.targetName}
        </span>
        {running && <span className="shrink-0 text-foreground-muted text-xs">Running…</span>}
        {!running && check.retryResult && (
          <span
            className={classNames(
              "shrink-0 text-xs",
              failed ? "text-danger-strong" : "text-success-strong"
            )}
          >
            {failed ? "Failed again" : "Passed on retry"}
          </span>
        )}
        {retryable && failed && (
          <GuardedButton
            size="xs"
            variant="outline"
            reason={reason}
            aria-label={`Retry ${check.targetName}`}
            onPress={onRetry}
          >
            <Icon icon="mdi:reload" />
            Retry
          </GuardedButton>
        )}
      </div>
      {failed && check.message && (
        <div className="min-w-0 pl-6 text-xs">
          <p className="truncate font-mono text-foreground-muted" title={check.message}>
            {firstLine(check.message)}
          </p>
          <button
            type="button"
            aria-expanded={showMessage}
            className="text-custom-blue-600 hover:underline"
            onClick={() => setShowMessage(!showMessage)}
          >
            {showMessage ? "Hide the full message" : "Show the full message"}
          </button>
          {showMessage && (
            <div className="mt-1">
              <CodeViewer>{check.message}</CodeViewer>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** One check: artifact definitions with failures get "Retry failed"; other rows show their result only. */
function ValidatorRow({ validator, sim }: { validator: ProtoValidator; sim: SimulatedChecks }) {
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(0);
  const failed = failedOf(validator);
  const runningSteps = runningOf(validator);
  const running = isRunning(validator);
  const artifact = isArtifact(validator);
  const reason = !sim.isAuthenticated ? SIGNED_OUT : running ? RUNNING : undefined;
  const name = nameOf(validator);
  const total = validator.checks.length;
  const rejections = sim.rejections.filter((r) => r.validatorId === validator.id);
  const checks = failedFirst(validator.checks);
  const pages = Math.max(1, Math.ceil(checks.length / PAGE_SIZE));
  const visible = checks.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  const retry = (checkIds?: string[]) => {
    sim.retryFailed(validator.id, checkIds);
    const step = checkIds ? validator.checks.find((c) => c.id === checkIds[0]) : undefined;
    started(step ? `Retrying ${step.targetName}` : `Retrying the failed artifacts of ${name}`);
  };

  const meta = running
    ? runningSteps.length > 0
      ? `Running ${stepNoun(validator, runningSteps.length)}…`
      : "Running…"
    : hasSteps(validator)
      ? stepNoun(validator, total)
      : `${KIND_LABELS[validator.kind]} check`;

  return (
    <section className="rounded-md bg-content" aria-label={name}>
      <div className="flex min-h-11 items-center gap-2 p-2">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="flex min-w-0 flex-1 items-center gap-2 rounded text-left font-semibold"
        >
          <Icon icon={open ? "mdi:chevron-down" : "mdi:chevron-right"} className="shrink-0" />
          <StateIcon validator={validator} />
          <span className="min-w-0 truncate" title={validator.label}>
            {name}
          </span>
        </button>

        <span className="shrink-0 text-foreground-muted text-xs tabular-nums">{meta}</span>
        {failed.length > 0 && (
          <Badge variant="red" className="shrink-0 tabular-nums">
            {formatCount(failed.length)} failed
          </Badge>
        )}

        {artifact && failed.length > 0 && (
          <GuardedButton
            size="xs"
            variant="outline"
            reason={reason}
            onPress={() => retry()}
            aria-label={`Retry the failed artifacts of ${name}`}
          >
            <Icon icon="mdi:reload" />
            Retry failed
          </GuardedButton>
        )}
      </div>

      {rejections.map((r) => (
        <RejectionNotice key={r.id} rejection={r} onDismiss={() => sim.dismissRejection(r.id)} />
      ))}

      {open && (
        <div className="flex flex-col">
          <div className="grid min-w-0 grid-cols-1 gap-2 p-2 2xl:grid-cols-2">
            {visible.map((check) => (
              <CheckCard
                key={check.id}
                check={check}
                retryable={artifact}
                reason={reason}
                onRetry={() => retry([check.id])}
              />
            ))}
          </div>
          {pages > 1 && (
            <div className="flex items-center justify-end gap-2 p-2 text-xs">
              <Button
                size="xs"
                variant="ghost"
                isDisabled={page === 0}
                onPress={() => setPage(page - 1)}
              >
                Previous
              </Button>
              <span className="tabular-nums">
                {formatCount(page * PAGE_SIZE + 1)}–
                {formatCount(Math.min((page + 1) * PAGE_SIZE, checks.length))} of{" "}
                {formatCount(checks.length)}
              </span>
              <Button
                size="xs"
                variant="ghost"
                isDisabled={page >= pages - 1}
                onPress={() => setPage(page + 1)}
              >
                Next
              </Button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

export function InlineRev04({
  dataset,
  outcome,
  tabBadge,
}: {
  dataset: DatasetName;
  outcome: Outcome;
  tabBadge: string;
}) {
  const sim = useSimulatedChecks(dataset, outcome);
  const kinds = [...new Set(sim.validators.map((v) => v.kind))] as ValidatorKind[];
  const artifacts = sim.validators.filter(isArtifact);
  const failedCount = (list: ProtoValidator[]) => list.reduce((n, v) => n + failedOf(v).length, 0);
  const retryable = artifacts.filter((v) => !isRunning(v) && failedOf(v).length > 0);
  const waiting = artifacts.filter((v) => isRunning(v) && failedOf(v).length > 0);
  const failedArtifacts = failedCount(retryable) + failedCount(waiting);
  const otherFailedKinds = kinds.filter(
    (kind) =>
      kind !== ARTIFACT &&
      sim.validators.some((v) => v.kind === kind && !isRunning(v) && v.conclusion === "failure")
  );
  const otherTypes = listOf(otherFailedKinds.map(typeOf));
  const totalFailed = failedCount(sim.validators);

  return (
    <PageFrame
      checksBadge={
        tabBadge === "Failed artifacts" && failedArtifacts > 0 ? (
          <Badge variant="red" className="rounded-full font-medium tabular-nums">
            {formatCount(failedArtifacts)} failed
          </Badge>
        ) : (
          <Badge className="rounded-full font-medium text-foreground-muted tabular-nums">
            {sim.validators.length}
          </Badge>
        )
      }
    >
      <div className="grow bg-background text-sm">
        {sim.validators.length > 0 && (
          <div className="m-4 flex flex-wrap justify-center">
            {kinds.map((kind) => {
              const ofKind = sim.validators.filter((v) => v.kind === kind);
              return (
                <div key={kind} className="flex flex-col items-center p-2">
                  <PieChart data={pieData(ofKind)} />
                  <TypeMenu kind={kind} validators={ofKind} sim={sim} />
                </div>
              );
            })}
          </div>
        )}

        {sim.validators.length > 0 && (
          <div className="mx-4 mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md bg-content p-3">
            <div className="min-w-0 flex-1">
              <p className="font-semibold tabular-nums">
                {failedArtifacts > 0
                  ? `${plural(failedArtifacts, "artifact", "artifacts")} failed in ${plural(retryable.length + waiting.length, "definition", "definitions")}`
                  : totalFailed > 0
                    ? "No artifact failed"
                    : "No check failed"}
              </p>
              {waiting.length > 0 && (
                <p className="text-foreground-muted text-xs">
                  {plural(failedCount(waiting), "failure", "failures")} can be retried when their
                  definition finishes.
                </p>
              )}
              {otherFailedKinds.length > 0 && (
                <p className="text-foreground-muted text-xs">
                  {otherTypes.charAt(0).toUpperCase() + otherTypes.slice(1)} checks also failed. Run
                  them again from the menu under their chart.
                </p>
              )}
            </div>
            <GuardedButton
              variant="ghost"
              size="sm"
              reason={!sim.isAuthenticated ? SIGNED_OUT : undefined}
              onPress={() => {
                sim.runAll();
                started("Running all checks again");
              }}
            >
              Run all checks again
            </GuardedButton>
            {retryable.length > 0 && (
              <GuardedButton
                variant="primary"
                size="sm"
                reason={!sim.isAuthenticated ? SIGNED_OUT : undefined}
                onPress={() => {
                  sim.retryFailedOfKind(ARTIFACT);
                  started(
                    `Retrying the failed artifacts of ${plural(retryable.length, "definition", "definitions")}`
                  );
                }}
              >
                <Icon icon="mdi:reload" />
                Retry failed artifacts
              </GuardedButton>
            )}
          </div>
        )}

        {sim.validators.length === 0 ? (
          <NoDataFound message="No checks for this proposed change." />
        ) : (
          <div className="space-y-2 p-4 pt-0">
            {sim.validators.map((v) => (
              <ValidatorRow key={v.id} validator={v} sim={sim} />
            ))}
          </div>
        )}
      </div>
    </PageFrame>
  );
}
