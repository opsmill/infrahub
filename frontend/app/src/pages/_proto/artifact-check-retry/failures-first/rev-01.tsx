// PROTOTYPE design-jam artifact-check-retry
// Direction "Failures first": every failed artifact is pulled into one panel above the checks, grouped by definition, where all retries happen.

import {
  Button,
  type ButtonProps,
  Card,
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
const plural = (n: number, one: string, many: string) =>
  `${formatCount(n)} ${n === 1 ? one : many}`;
const firstLine = (message: string) => message.split("\n")[0] ?? "";

function GuardedButton({ reason, onPress, ...props }: ButtonProps & { reason?: string }) {
  const button = (
    <Button {...props} isDisabledAndFocusable={!!reason} onPress={reason ? undefined : onPress} />
  );
  return reason ? <Tooltip message={reason}>{button}</Tooltip> : button;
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
      className="flex items-start gap-2 rounded-md border border-warning-border bg-warning-surface/60 p-2 text-warning"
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

function FailureRow({
  check,
  retried,
  reason,
  onRetry,
}: {
  check: ProtoCheck;
  retried: boolean;
  reason?: string;
  onRetry: () => void;
}) {
  const [showMessage, setShowMessage] = useState(false);
  const rendering = check.conclusion === null;
  const failed = isUnresolved(check);
  return (
    <li className="flex min-w-0 flex-col gap-1 border-t px-3 py-2 first:border-t-0">
      <div className="flex min-h-7 items-center gap-2">
        {rendering ? (
          <Spinner className="size-4 shrink-0" />
        ) : failed ? (
          <Icon icon="mdi:warning" className="shrink-0 text-danger-strong" />
        ) : (
          <Icon icon="mdi:check-circle-outline" className="shrink-0 text-success-strong" />
        )}
        <span
          className={classNames(
            "w-72 min-w-0 shrink-0 truncate",
            !failed && !rendering && "text-foreground-muted"
          )}
          title={check.targetName}
        >
          {check.targetName}
        </span>
        <span
          className="min-w-0 flex-1 truncate font-mono text-foreground-muted text-xs"
          title={check.message}
        >
          {rendering
            ? "Rendering…"
            : failed
              ? firstLine(check.message)
              : retried
                ? "Passed on retry"
                : ""}
        </span>
        {failed && retried && (
          <span className="shrink-0 text-danger-strong text-xs">Failed again</span>
        )}
        {failed && (
          <button
            type="button"
            aria-expanded={showMessage}
            className="shrink-0 text-custom-blue-600 text-xs hover:underline"
            onClick={() => setShowMessage(!showMessage)}
          >
            {showMessage ? "Hide message" : "Message"}
          </button>
        )}
        {failed && (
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
      {showMessage && failed && (
        <div className="pl-6">
          <CodeViewer>{check.message}</CodeViewer>
        </div>
      )}
    </li>
  );
}

function FailureGroup({
  validator,
  sim,
  perGroup,
  onRetry,
}: {
  validator: ProtoValidator;
  sim: SimulatedChecks;
  perGroup: number;
  onRetry: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const name = validator.definition?.name ?? validator.label;
  const failed = failedOf(validator);
  const running = isRunning(validator);
  const reason = !sim.isAuthenticated ? SIGNED_OUT : running ? RUNNING : undefined;
  const rows = validator.checks.filter(
    (c) => isUnresolved(c) || c.conclusion === null || c.retryResult === "passed"
  );
  const visible = expanded ? rows : rows.slice(0, perGroup);
  const rejections = sim.rejections.filter((r) => r.validatorId === validator.id);

  const retry = (checkIds?: string[]) => {
    const ids = checkIds ?? failed.map((c) => c.id);
    onRetry();
    sim.retryFailed({ validatorId: validator.id, checkIds });
    toast(
      <Alert
        type={ALERT_TYPES.SUCCESS}
        message={`Retrying ${plural(ids.length, "failed artifact", "failed artifacts")} of ${name}`}
      />
    );
  };

  return (
    <section aria-label={name} className="rounded-md border bg-content">
      <header className="flex min-h-11 flex-wrap items-center gap-x-3 gap-y-1 border-b px-3 py-2">
        <div className="flex min-w-0 flex-1 items-center gap-2">
          {running && <Spinner className="size-4 shrink-0" />}
          <h3 className="min-w-0 truncate font-semibold" title={name}>
            {name}
          </h3>
        </div>
        <span className="shrink-0 text-foreground-muted text-xs tabular-nums">
          {running
            ? `${plural(failed.length, "failure", "failures")} so far, checks still running`
            : failed.length === 0
              ? "No failure left"
              : `${formatCount(failed.length)} of ${plural(validator.checks.length, "artifact", "artifacts")} failed`}
        </span>
        {failed.length > 0 && (
          <GuardedButton
            size="xs"
            variant="outline"
            reason={reason}
            onPress={() => retry()}
            aria-label={`Retry ${plural(failed.length, "failed artifact", "failed artifacts")} of ${name}`}
          >
            <Icon icon="mdi:reload" />
            Retry {formatCount(failed.length)}
          </GuardedButton>
        )}
        <MenuTrigger>
          <Button size="xs" shape="square" variant="ghost" aria-label={`More actions for ${name}`}>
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
      </header>
      {rejections.length > 0 && (
        <div className="flex flex-col gap-2 p-2">
          {rejections.map((r) => (
            <RejectionNotice
              key={r.id}
              rejection={r}
              onDismiss={() => sim.dismissRejection(r.id)}
            />
          ))}
        </div>
      )}
      <ul>
        {visible.map((check) => (
          <FailureRow
            key={check.id}
            check={check}
            retried={check.retryResult !== undefined}
            reason={reason}
            onRetry={() => retry([check.id])}
          />
        ))}
      </ul>
      {rows.length > perGroup && (
        <div className="border-t px-3 py-1.5">
          <button
            type="button"
            aria-expanded={expanded}
            className="text-custom-blue-600 text-xs hover:underline"
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? "Show fewer" : `Show all ${formatCount(rows.length)}`}
          </button>
        </div>
      )}
    </section>
  );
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

function AllChecksRow({ validator }: { validator: ProtoValidator }) {
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(0);
  const checks = [
    ...validator.checks.filter((c) => c.conclusion !== "success"),
    ...validator.checks.filter((c) => c.conclusion === "success"),
  ];
  const pages = Math.max(1, Math.ceil(checks.length / PAGE_SIZE));
  const visible = checks.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const failed = failedOf(validator).length;
  return (
    <section className="rounded-md bg-content" aria-label={validator.label}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex min-h-11 w-full min-w-0 items-center gap-2 p-2 text-left font-semibold"
      >
        <Icon icon={open ? "mdi:chevron-down" : "mdi:chevron-right"} className="shrink-0" />
        {isRunning(validator) ? (
          <Spinner className="size-4 shrink-0" />
        ) : validator.conclusion === "success" ? (
          <Icon icon="mdi:check-circle-outline" className="shrink-0 text-success-strong" />
        ) : (
          <Icon icon="mdi:warning" className="shrink-0 text-danger-strong" />
        )}
        <span className="min-w-0 flex-1 truncate" title={validator.label}>
          {validator.label}
        </span>
        {failed > 0 && (
          <Badge variant="red" className="shrink-0 tabular-nums">
            {formatCount(failed)} failed
          </Badge>
        )}
      </button>
      {open && (
        <div className="flex flex-col">
          <ul className="grid min-w-0 grid-cols-1 gap-2 p-2 2xl:grid-cols-2">
            {visible.map((check) => (
              <li
                key={check.id}
                className={classNames(
                  "flex min-w-0 items-center gap-2 rounded-md border border-l-4 bg-content-muted p-2",
                  check.conclusion === "success"
                    ? "border-l-green-400"
                    : check.conclusion === null
                      ? "border-l-yellow-400"
                      : "border-l-red-400"
                )}
              >
                <span className="min-w-0 truncate" title={check.name}>
                  {check.targetName}
                </span>
              </li>
            ))}
          </ul>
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

export function FailuresFirstRev01({
  dataset,
  outcome,
  tabBadge,
  perGroup,
}: {
  dataset: DatasetName;
  outcome: Outcome;
  tabBadge: string;
  perGroup: number;
}) {
  const sim = useSimulatedChecks(dataset, outcome);
  // A group stays after its last failure passes, so the engineer views the result of the retry.
  const [touched, setTouched] = useState<Set<string>>(new Set());
  const touch = (ids: string[]) => setTouched((t) => new Set([...t, ...ids]));
  const kinds = [...new Set(sim.validators.map((v) => v.kind))] as ValidatorKind[];
  const artifacts = sim.validators.filter(isArtifact);
  const groups = artifacts.filter(
    (v) =>
      failedOf(v).length > 0 || v.checks.some((c) => c.conclusion === null) || touched.has(v.id)
  );
  const retryable = artifacts.filter((v) => !isRunning(v) && failedOf(v).length > 0);
  const retryableCount = retryable.reduce((n, v) => n + failedOf(v).length, 0);
  const totalFailed = artifacts.reduce((n, v) => n + failedOf(v).length, 0);
  const orphanRejections = sim.rejections.filter(
    (r) => !groups.some((g) => g.id === r.validatorId)
  );

  const retryAll = () => {
    touch(retryable.map((v) => v.id));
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
      <div className="flex grow flex-col gap-4 bg-background p-4 text-sm">
        {sim.validators.length === 0 ? (
          <NoDataFound message="No checks for this proposed change." />
        ) : (
          <>
            <Card className="flex flex-col gap-3 p-3" aria-label="Failed artifacts">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <div className="min-w-0 flex-1">
                  {totalFailed > 0 ? (
                    <h2 className="flex items-center gap-2 font-semibold text-base">
                      Failed artifacts
                      <Badge variant="red" className="tabular-nums">
                        {formatCount(totalFailed)}
                      </Badge>
                    </h2>
                  ) : (
                    <h2 className="flex items-center gap-2 font-semibold text-base">
                      <Icon icon="mdi:check-circle-outline" className="text-success-strong" />
                      No artifact failed to render
                    </h2>
                  )}
                  {totalFailed > retryableCount && (
                    <p className="text-foreground-muted text-xs">
                      {plural(totalFailed - retryableCount, "failure", "failures")} can be retried
                      when the checks of their definition finish.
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
                    Retry all {formatCount(retryableCount)}
                  </GuardedButton>
                )}
              </div>
              {orphanRejections.map((r) => (
                <RejectionNotice
                  key={r.id}
                  rejection={r}
                  onDismiss={() => sim.dismissRejection(r.id)}
                />
              ))}
              {groups.map((v) => (
                <FailureGroup
                  key={v.id}
                  validator={v}
                  sim={sim}
                  perGroup={perGroup}
                  onRetry={() => touch([v.id])}
                />
              ))}
            </Card>

            <section aria-label="All checks" className="flex flex-col gap-2">
              <div className="flex items-center gap-4">
                <h2 className="font-semibold text-base">All checks</h2>
                <div className="flex">
                  {kinds.map((kind) => (
                    <div key={kind} className="flex flex-col items-center">
                      <PieChart data={pieData(sim.validators.filter((v) => v.kind === kind))} />
                      <span className="text-xs">{KIND_LABELS[kind]}</span>
                    </div>
                  ))}
                </div>
              </div>
              {sim.validators.map((v) => (
                <AllChecksRow key={v.id} validator={v} />
              ))}
            </section>
          </>
        )}
      </div>
    </PageFrame>
  );
}
