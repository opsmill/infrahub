// PROTOTYPE design-jam artifact-check-retry
// Direction "At every level": each retry action sits on the thing it retries — the page, a definition row, a check card.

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
} from "../fixtures-v1";
import { PageFrame } from "../page-frame-v1";
import {
  type Outcome,
  type RejectedTask,
  type SimulatedChecks,
  useSimulatedChecks,
} from "../use-simulated-checks-v1";

const PAGE_SIZE = 10;
const SIGNED_OUT = "Sign in to retry checks";
const RUNNING = "Wait for these checks to finish";

const isArtifact = (v: ProtoValidator) => v.kind === "CoreArtifactValidator";
const isRunning = (v: ProtoValidator) => v.state !== "completed";
const failedOf = (v: ProtoValidator) => v.checks.filter(isUnresolved);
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

function CheckCard({
  check,
  canRetry,
  retried,
  reason,
  onRetry,
}: {
  check: ProtoCheck;
  canRetry: boolean;
  retried: boolean;
  reason?: string;
  onRetry: () => void;
}) {
  const [showMessage, setShowMessage] = useState(false);
  const failed = isUnresolved(check);
  const rendering = check.conclusion === null;
  return (
    <div
      className={classNames(
        "flex min-w-0 flex-col gap-1 rounded-md border border-l-4 bg-content-muted p-2",
        rendering ? "border-l-yellow-400" : failed ? "border-l-red-400" : "border-l-green-400"
      )}
    >
      <div className="flex min-h-7 items-center gap-2">
        {rendering ? (
          <Spinner className="size-4 shrink-0" />
        ) : failed ? (
          <Icon icon="mdi:warning" className="shrink-0 text-danger-strong" />
        ) : (
          <Icon icon="mdi:check-circle-outline" className="shrink-0 text-success-strong" />
        )}
        <span className="min-w-0 flex-1 truncate" title={check.name}>
          {check.targetName}
        </span>
        {rendering && <span className="shrink-0 text-foreground-muted text-xs">Rendering…</span>}
        {!rendering && retried && (
          <span
            className={classNames(
              "shrink-0 text-xs",
              failed ? "text-danger-strong" : "text-success-strong"
            )}
          >
            {failed ? "Failed again" : "Passed on retry"}
          </span>
        )}
        {failed && canRetry && (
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

function ValidatorRow({ validator, sim }: { validator: ProtoValidator; sim: SimulatedChecks }) {
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(0);
  const failed = failedOf(validator);
  const rendering = renderingOf(validator);
  const running = isRunning(validator);
  const artifact = isArtifact(validator);
  const reason = !sim.isAuthenticated ? SIGNED_OUT : running ? RUNNING : undefined;
  const name = validator.definition?.name ?? validator.label;
  const rejections = sim.rejections.filter((r) => r.validatorId === validator.id);
  const checks = failedFirst(validator.checks);
  const pages = Math.max(1, Math.ceil(checks.length / PAGE_SIZE));
  const visible = checks.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  const retry = (checkIds?: string[]) => {
    const ids = checkIds ?? failed.map((c) => c.id);
    sim.retryFailed({ validatorId: validator.id, checkIds });
    toast(
      <Alert
        type={ALERT_TYPES.SUCCESS}
        message={`Retrying ${plural(ids.length, "failed artifact", "failed artifacts")} of ${name}`}
      />
    );
  };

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
            {artifact ? name : validator.label}
          </span>
        </button>

        <span className="shrink-0 text-foreground-muted text-xs tabular-nums">
          {running && rendering.length > 0
            ? `Rendering ${formatCount(rendering.length)}`
            : running
              ? "Running"
              : artifact
                ? `${formatCount(validator.checks.length)} artifacts`
                : KIND_LABELS[validator.kind]}
        </span>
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
            aria-label={`Retry ${plural(failed.length, "failed artifact", "failed artifacts")} of ${name}`}
          >
            <Icon icon="mdi:reload" />
            Retry {formatCount(failed.length)} failed
          </GuardedButton>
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
                disabledKeys={reason ? ["changed"] : []}
                onAction={(key) => {
                  if (key === "changed") sim.runChanged(validator.id);
                }}
              >
                <MenuItem id="changed" textValue="Run changed artifacts again">
                  <span className="flex flex-col">
                    <span>Run changed artifacts again</span>
                    <span className="max-w-64 text-foreground-muted text-xs">
                      Renders again the artifacts this branch changes. Failures it does not change
                      stay failed.
                    </span>
                  </span>
                </MenuItem>
              </Menu>
            </Popover>
          </MenuTrigger>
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
                canRetry={artifact}
                retried={check.retryResult !== undefined}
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

export function InlineRev01({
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
  const retryable = artifacts.filter((v) => !isRunning(v) && failedOf(v).length > 0);
  const retryableCount = retryable.reduce((n, v) => n + failedOf(v).length, 0);
  const waiting = artifacts.filter((v) => isRunning(v) && failedOf(v).length > 0);
  const waitingCount = waiting.reduce((n, v) => n + failedOf(v).length, 0);
  const totalFailed = retryableCount + waitingCount;

  const retryAll = () => {
    for (const v of retryable) sim.retryFailed({ validatorId: v.id });
    toast(
      <Alert
        type={ALERT_TYPES.SUCCESS}
        message={`Retrying ${plural(retryableCount, "failed artifact", "failed artifacts")} in ${plural(retryable.length, "definition", "definitions")}`}
      />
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
        {sim.validators.length > 0 && (
          <div className="m-4 flex justify-center">
            {kinds.map((kind) => (
              <div key={kind} className="flex flex-col items-center p-2">
                <PieChart data={pieData(sim.validators.filter((v) => v.kind === kind))} />
                <span className="text-xs">{KIND_LABELS[kind]}</span>
              </div>
            ))}
          </div>
        )}

        {sim.validators.length > 0 && (
          <div className="mx-4 mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md bg-content p-3">
            <div className="min-w-0 flex-1">
              {totalFailed > 0 ? (
                <p className="font-semibold tabular-nums">
                  {plural(totalFailed, "artifact", "artifacts")} failed to render
                </p>
              ) : (
                <p className="font-semibold">No artifact failed to render</p>
              )}
              {waitingCount > 0 && (
                <p className="text-foreground-muted text-xs">
                  {plural(waitingCount, "failure", "failures")} in{" "}
                  {waiting.map((v) => v.definition?.name).join(", ")} can be retried when its checks
                  finish.
                </p>
              )}
            </div>
            <GuardedButton
              variant="ghost"
              size="sm"
              reason={!sim.isAuthenticated ? SIGNED_OUT : undefined}
              onPress={sim.runAll}
            >
              Run all checks again
            </GuardedButton>
            {retryableCount > 0 && (
              <GuardedButton
                variant="primary"
                size="sm"
                reason={!sim.isAuthenticated ? SIGNED_OUT : undefined}
                onPress={retryAll}
              >
                <Icon icon="mdi:reload" />
                Retry {plural(retryableCount, "failed artifact", "failed artifacts")}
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
