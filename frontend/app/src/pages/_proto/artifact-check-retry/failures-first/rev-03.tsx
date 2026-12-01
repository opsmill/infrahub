// PROTOTYPE design-jam artifact-check-retry
// Direction "Failures first", rev 3: rev 2 with the fixes from the review of 2026-12-01 (retry state in the summary,
// stable retry button, row names and types, charts out of the keyboard order, loading and error states).

import {
  Button,
  type ButtonProps,
  Menu,
  MenuItem,
  MenuTrigger,
  Popover,
  Tooltip,
} from "@infrahub/ui";
import { useState } from "react";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
import { CodeViewer } from "@/shared/components/editor/code/code-viewer";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { ModalConfirm } from "@/shared/components/modals/modal-confirm";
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
} from "../fixtures-v1";
import { PageFrame } from "../page-frame-v1";
import {
  bareName,
  ChecksLoadState,
  ChecksPie,
  isLoadState,
  type LoadState,
  pieLabel,
  RunningIcon,
  useLoadState,
  useRetryTracker,
} from "../review-parts-v1";
import {
  type Outcome,
  type RejectedTask,
  type SimulatedChecks,
  useSimulatedChecks,
} from "../use-simulated-checks-v2";

const PAGE_SIZE = 10;
const SIGNED_OUT = "Sign in to retry checks";
const RUNNING = "Wait for these checks to finish";
const RETRYING = "Wait for the retry to finish";

const started = (message: string) => toast(<Alert type={ALERT_TYPES.SUCCESS} message={message} />);

const isArtifact = (v: ProtoValidator) => v.kind === "CoreArtifactValidator";
const isRunning = (v: ProtoValidator) => v.state !== "completed";
const failedOf = (v: ProtoValidator) => v.checks.filter(isUnresolved);
/** Only artifact checks run per target here, so the failures of any other running check are out of date. */
const liveFailedOf = (v: ProtoValidator) => (!isArtifact(v) && isRunning(v) ? [] : failedOf(v));
const nameOf = (v: ProtoValidator) => v.definition?.name ?? bareName(v.label);
const renderingOf = (v: ProtoValidator) => v.checks.filter((c) => c.conclusion === null);
const plural = (n: number, one: string, many: string) =>
  `${formatCount(n)} ${n === 1 ? one : many}`;
const firstLine = (message: string) => message.split("\n")[0] ?? "";

/** Failed checks first, then the rest, as #11735 orders them. */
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
    { name: "Success", value: success, className: "text-success-strong" },
    { name: "In progress", value: running, className: "text-warning-strong" },
    { name: "Failure", value: failure, className: "text-danger-strong" },
  ].filter((slice) => slice.value > 0);
};

function StateIcon({ validator }: { validator: ProtoValidator }) {
  if (isRunning(validator)) return <RunningIcon />;
  return validator.conclusion === "success" ? (
    <Icon icon="mdi:check-circle-outline" className="shrink-0 text-success-strong" />
  ) : (
    <Icon icon="mdi:warning" className="shrink-0 text-danger-strong" />
  );
}

/** A retry the backend rejected, with the action its message names next to it. */
function RejectionNotice({
  rejection,
  actionReason,
  onAction,
  onDismiss,
}: {
  rejection: RejectedTask;
  actionReason?: string;
  onAction: () => void;
  onDismiss: () => void;
}) {
  return (
    <div
      role="status"
      className="mx-2 mb-2 flex items-start gap-2 rounded-md border border-warning-border bg-warning-surface/60 p-2 text-warning"
    >
      <Icon icon="mdi:alert-outline" className="mt-0.5 shrink-0" />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <p className="font-semibold">The retry did not run.</p>
        <p className="break-words">{rejection.message}</p>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <GuardedButton size="xs" variant="outline" reason={actionReason} onPress={onAction}>
            Run artifact checks again
          </GuardedButton>
          <a href="#tasks" className="underline">
            View the failed task in Tasks
          </a>
        </div>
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

function CheckCard({
  check,
  isArtifactCheck,
  reason,
  onRetry,
  onRender,
}: {
  check: ProtoCheck;
  isArtifactCheck: boolean;
  reason?: string;
  onRetry: () => void;
  onRender: () => void;
}) {
  const [showMessage, setShowMessage] = useState(false);
  const failed = isUnresolved(check);
  const rendering = check.conclusion === null;
  return (
    <div
      className={classNames(
        "flex min-w-0 flex-col gap-1 rounded-md border border-l-4 bg-content-muted p-2",
        rendering ? "border-l-warning" : failed ? "border-l-danger" : "border-l-success"
      )}
    >
      <div className="flex min-h-7 items-center gap-2">
        {rendering ? (
          <RunningIcon />
        ) : failed ? (
          <Icon icon="mdi:warning" className="shrink-0 text-danger-strong" />
        ) : (
          <Icon icon="mdi:check-circle-outline" className="shrink-0 text-success-strong" />
        )}
        <span className="min-w-0 flex-1 truncate" title={check.name}>
          {check.targetName}
        </span>
        {rendering && <span className="shrink-0 text-foreground-muted text-xs">Rendering…</span>}
        {!rendering && check.retryResult && (
          <span
            className={classNames(
              "shrink-0 text-xs",
              failed ? "text-danger-strong" : "text-success-strong"
            )}
          >
            {failed ? "Failed again" : "Passed on retry"}
          </span>
        )}
        {isArtifactCheck && failed && (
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
        {isArtifactCheck && check.conclusion === "success" && (
          <Tooltip message={reason ?? "Render again"}>
            <Button
              size="xs"
              shape="square"
              variant="ghost"
              isDisabledAndFocusable={!!reason}
              aria-label={`Render ${check.targetName} again`}
              onPress={reason ? undefined : onRender}
            >
              <Icon icon="mdi:reload" />
            </Button>
          </Tooltip>
        )}
      </div>
      {failed && (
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

function ValidatorRow({
  validator,
  sim,
  open,
  onOpenChange,
  onRetried,
}: {
  validator: ProtoValidator;
  sim: SimulatedChecks;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onRetried: (ids: string[]) => void;
}) {
  const setOpen = onOpenChange;
  const [page, setPage] = useState(0);
  const [confirmRenderAll, setConfirmRenderAll] = useState(false);
  const failed = liveFailedOf(validator);
  const rendering = renderingOf(validator);
  const running = isRunning(validator);
  const artifact = isArtifact(validator);
  const reason = !sim.isAuthenticated ? SIGNED_OUT : running ? RUNNING : undefined;
  const name = nameOf(validator);
  const rejections = sim.rejections.filter((r) => r.validatorId === validator.id);
  const checks = failedFirst(validator.checks);
  const pages = Math.max(1, Math.ceil(checks.length / PAGE_SIZE));
  const visible = checks.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  const total = validator.checks.length;
  const kindLabel = KIND_LABELS[validator.kind].toLowerCase();

  const retry = (checkIds?: string[]) => {
    const ids = checkIds ?? failed.map((c) => c.id);
    sim.retryFailed({ validatorId: validator.id, checkIds });
    onRetried([validator.id]);
    started(`Retrying ${plural(ids.length, "failed artifact", "failed artifacts")} of ${name}`);
  };

  const renderOne = (check: ProtoCheck) => {
    sim.renderTargets(validator.id, [check.id]);
    started(`Rendering ${check.targetName} again`);
  };

  const renderAll = () => {
    setConfirmRenderAll(false);
    sim.renderTargets(validator.id);
    started(`Rendering ${plural(total, "artifact", "artifacts")} of ${name} again`);
  };

  return (
    <section
      id={`row-${validator.id}`}
      className="scroll-mt-4 rounded-md bg-content"
      aria-label={name}
    >
      <div className="flex min-h-11 items-center gap-2 p-2">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="flex min-w-40 flex-1 items-center gap-2 rounded text-left font-semibold"
        >
          <Icon icon={open ? "mdi:chevron-down" : "mdi:chevron-right"} className="shrink-0" />
          <StateIcon validator={validator} />
          <span className="min-w-0 truncate" title={name}>
            {name}
          </span>
          {running && <span className="sr-only">(running)</span>}
        </button>

        <span className="min-w-0 truncate text-foreground-muted text-xs tabular-nums">
          {KIND_LABELS[validator.kind]} check
          {running && rendering.length > 0
            ? ` · Rendering ${plural(rendering.length, "artifact", "artifacts")}…`
            : running
              ? " · Running…"
              : artifact
                ? ` · ${plural(total, "artifact", "artifacts")}`
                : ""}
        </span>
        {failed.length > 0 && (
          <Badge variant="red" className="shrink-0 tabular-nums">
            {formatCount(failed.length)} failed
          </Badge>
        )}

        {artifact && (
          <MenuTrigger>
            <Button
              size="xs"
              shape="square"
              variant="ghost"
              aria-label={`More actions for ${name}`}
            >
              <Icon icon="mdi:dots-vertical" />
            </Button>
            <Popover placement="bottom end">
              <Menu
                disabledKeys={reason ? ["changed", "all"] : []}
                onAction={(key) => {
                  if (key === "changed") {
                    sim.runChanged(validator.id);
                    started(`Rendering the changed artifacts of ${name} again`);
                  }
                  if (key === "all") setConfirmRenderAll(true);
                }}
              >
                <MenuItem id="changed" textValue="Render changed artifacts again">
                  <span className="flex flex-col">
                    <span>Render changed artifacts again</span>
                    <span className="max-w-64 text-foreground-muted text-xs">
                      Only the artifacts this branch changes. Failures it does not change stay
                      failed.
                    </span>
                  </span>
                </MenuItem>
                <MenuItem id="all" textValue={`Render all ${formatCount(total)} artifacts again`}>
                  <span className="flex flex-col">
                    <span>Render all {formatCount(total)} artifacts again</span>
                    <span className="max-w-64 text-foreground-muted text-xs">
                      Every artifact of this definition, including those that passed.
                    </span>
                  </span>
                </MenuItem>
              </Menu>
            </Popover>
          </MenuTrigger>
        )}

        {!artifact && (
          <MenuTrigger>
            <Button
              size="xs"
              shape="square"
              variant="ghost"
              aria-label={`More actions for ${name}`}
            >
              <Icon icon="mdi:dots-vertical" />
            </Button>
            <Popover placement="bottom end">
              <Menu
                disabledKeys={reason ? ["kind"] : []}
                onAction={() => {
                  sim.runKind(validator.kind);
                  started(`Running the ${kindLabel} checks again`);
                }}
              >
                <MenuItem id="kind" textValue={`Run ${kindLabel} checks again`}>
                  Run {kindLabel} checks again
                </MenuItem>
              </Menu>
            </Popover>
          </MenuTrigger>
        )}

        <ModalConfirm
          isOpen={confirmRenderAll}
          onOpenChange={setConfirmRenderAll}
          title={`Render all ${plural(total, "artifact", "artifacts")} of ${name} again?`}
          description={`This renders every artifact of the definition again, including the ${formatCount(total - failed.length)} that passed, and replaces their check results. It can take several minutes.`}
          confirmLabel={`Render ${plural(total, "artifact", "artifacts")}`}
          onConfirm={renderAll}
        />
      </div>

      {rejections.map((r) => (
        <RejectionNotice
          key={r.id}
          rejection={r}
          actionReason={!sim.isAuthenticated ? SIGNED_OUT : undefined}
          onAction={() => {
            sim.dismissRejection(r.id);
            sim.runKind("CoreArtifactValidator");
            started("Running the artifact checks again");
          }}
          onDismiss={() => sim.dismissRejection(r.id)}
        />
      ))}

      {open && (
        <div className="flex flex-col">
          <div className="grid min-w-0 grid-cols-1 gap-2 p-2 2xl:grid-cols-2">
            {visible.map((check) => (
              <CheckCard
                key={check.id}
                check={check}
                isArtifactCheck={artifact}
                reason={reason}
                onRetry={() => retry([check.id])}
                onRender={() => renderOne(check)}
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

export function FailuresFirstRev03({
  dataset,
  outcome,
  tabBadge,
}: {
  dataset: DatasetName | LoadState;
  outcome: Outcome;
  tabBadge: string;
}) {
  const [load, reload] = useLoadState(dataset);
  const sim = useSimulatedChecks(isLoadState(dataset) ? "Worst case" : dataset, outcome);
  const tracker = useRetryTracker(sim.validators);
  const [openIds, setOpenIds] = useState<Set<string>>(new Set());
  const setOpen = (id: string, open: boolean) =>
    setOpenIds((current) => {
      const next = new Set(current);
      if (open) next.add(id);
      else next.delete(id);
      return next;
    });
  const view = (id: string) => {
    setOpen(id, true);
    requestAnimationFrame(() =>
      document.getElementById(`row-${id}`)?.scrollIntoView({ block: "start" })
    );
  };
  const kinds = [...new Set(sim.validators.map((v) => v.kind))] as ValidatorKind[];
  const artifacts = sim.validators.filter(isArtifact);
  const retryable = artifacts.filter((v) => !isRunning(v) && failedOf(v).length > 0);
  const retryableCount = retryable.reduce((n, v) => n + failedOf(v).length, 0);
  const waiting = artifacts.filter((v) => isRunning(v) && failedOf(v).length > 0);
  const waitingCount = waiting.reduce((n, v) => n + failedOf(v).length, 0);
  const totalFailed = retryableCount + waitingCount;
  const failedDefinitions = artifacts.filter(
    (v) => failedOf(v).length > 0 || renderingOf(v).length > 0
  );
  const retrying = artifacts.filter(
    (v) => tracker.retryingIds.includes(v.id) && renderingOf(v).length > 0
  );
  const retryingCount = retrying.reduce((n, v) => n + renderingOf(v).length, 0);
  const retryingText = `Retrying ${plural(retryingCount, "artifact", "artifacts")} in ${plural(retrying.length, "definition", "definitions")}…`;
  const retried = artifacts.flatMap((v) => v.checks).filter((c) => c.retryResult);
  const failedAgain = retried.filter((c) => c.retryResult === "failed").length;
  const retryOne = (v: ProtoValidator) => {
    sim.retryFailed({ validatorId: v.id });
    tracker.track([v.id]);
    started(
      `Retrying ${plural(failedOf(v).length, "failed artifact", "failed artifacts")} of ${v.definition?.name}`
    );
  };

  const retryAll = () => {
    for (const v of retryable) sim.retryFailed({ validatorId: v.id });
    tracker.track(retryable.map((v) => v.id));
    started(
      `Retrying ${plural(retryableCount, "failed artifact", "failed artifacts")} in ${plural(retryable.length, "definition", "definitions")}`
    );
  };

  return (
    <PageFrame
      checksBadge={
        tabBadge === "Failed artifacts" && totalFailed > 0 ? (
          <Badge variant="red" className="rounded-full font-medium tabular-nums">
            {formatCount(totalFailed)} failed
          </Badge>
        ) : (
          <Badge className="rounded-full font-medium text-foreground-muted tabular-nums">
            {sim.validators.length}
          </Badge>
        )
      }
    >
      <div className="grow bg-background text-sm">
        {load ? (
          <ChecksLoadState state={load} onRetry={reload} />
        ) : (
          <>
            {sim.validators.length > 0 && (
              <div className="m-4 flex flex-wrap justify-center">
                {kinds.map((kind) => {
                  const data = pieData(sim.validators.filter((v) => v.kind === kind));
                  return (
                    <div key={kind} className="flex flex-col items-center p-2">
                      <ChecksPie data={data} label={pieLabel(KIND_LABELS[kind], data)} />
                      <span aria-hidden="true" className="text-xs">
                        {KIND_LABELS[kind]}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}

            {sim.validators.length > 0 && (
              <div className="mx-4 mb-3 flex flex-col gap-2 rounded-md bg-content p-3">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  <div className="min-w-72 flex-1">
                    {totalFailed > 0 ? (
                      <p className="font-semibold tabular-nums">
                        {plural(totalFailed, "artifact", "artifacts")} failed to render
                      </p>
                    ) : retryingCount > 0 ? (
                      <p className="font-semibold tabular-nums">{retryingText}</p>
                    ) : (
                      <p className="font-semibold">No artifact failed to render</p>
                    )}
                    {retryingCount > 0 && totalFailed > 0 && (
                      <p className="text-foreground-muted text-xs tabular-nums">{retryingText}</p>
                    )}
                    {waitingCount > 0 && (
                      <p className="text-foreground-muted text-xs tabular-nums">
                        {plural(waitingCount, "failure", "failures")} can be retried when the checks
                        of their definition finish.
                      </p>
                    )}
                    {retryingCount === 0 && retried.length > 0 && (
                      <p className="text-foreground-muted text-xs tabular-nums">
                        Retried artifacts: {formatCount(retried.length - failedAgain)} passed,{" "}
                        {formatCount(failedAgain)} failed again.
                      </p>
                    )}
                    {!sim.isAuthenticated && (
                      <p className="text-foreground-muted text-xs">{SIGNED_OUT}.</p>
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
                  {(retryableCount > 0 || retryingCount > 0) && (
                    <GuardedButton
                      variant="primary"
                      size="sm"
                      className="min-w-52"
                      reason={
                        !sim.isAuthenticated
                          ? SIGNED_OUT
                          : retryableCount === 0
                            ? RETRYING
                            : undefined
                      }
                      onPress={retryAll}
                    >
                      {retryableCount > 0 ? (
                        <>
                          <Icon icon="mdi:reload" />
                          Retry {plural(retryableCount, "failed artifact", "failed artifacts")}
                        </>
                      ) : (
                        <>
                          <RunningIcon />
                          Retrying…
                        </>
                      )}
                    </GuardedButton>
                  )}
                </div>
                {failedDefinitions.length > 0 && (
                  <ul className="flex flex-col border-t">
                    {failedDefinitions.map((v) => {
                      const failedCount = failedOf(v).length;
                      const rendering = renderingOf(v).length;
                      const running = isRunning(v);
                      return (
                        <li
                          key={v.id}
                          className="flex min-h-10 items-center gap-2 border-b py-1 last:border-b-0"
                        >
                          <StateIcon validator={v} />
                          <button
                            type="button"
                            onClick={() => view(v.id)}
                            className="min-w-0 flex-1 truncate text-left text-custom-blue-600 hover:underline"
                            title={`View the checks of ${nameOf(v)}`}
                          >
                            {nameOf(v)}
                          </button>
                          <span className="min-w-0 truncate text-foreground-muted text-xs tabular-nums">
                            {running && rendering > 0
                              ? `Rendering ${plural(rendering, "artifact", "artifacts")}…`
                              : running
                                ? `${plural(failedCount, "failure", "failures")} so far, still running`
                                : failedCount === 0
                                  ? "No failure left"
                                  : `${formatCount(failedCount)} of ${plural(v.checks.length, "artifact", "artifacts")} failed`}
                          </span>
                          <div className="flex w-28 shrink-0 justify-end">
                            {failedCount > 0 && (
                              <GuardedButton
                                size="xs"
                                variant="outline"
                                reason={
                                  !sim.isAuthenticated ? SIGNED_OUT : running ? RUNNING : undefined
                                }
                                onPress={() => retryOne(v)}
                                aria-label={`Retry ${plural(failedCount, "failed artifact", "failed artifacts")} of ${nameOf(v)}`}
                              >
                                <Icon icon="mdi:reload" />
                                Retry failed
                              </GuardedButton>
                            )}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            )}

            {sim.validators.length === 0 ? (
              <NoDataFound message="No checks for this proposed change." />
            ) : (
              <div className="space-y-2 p-4 pt-0">
                {sim.validators.map((v) => (
                  <ValidatorRow
                    key={v.id}
                    validator={v}
                    sim={sim}
                    open={openIds.has(v.id)}
                    onOpenChange={(open) => setOpen(v.id, open)}
                    onRetried={tracker.track}
                  />
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </PageFrame>
  );
}
