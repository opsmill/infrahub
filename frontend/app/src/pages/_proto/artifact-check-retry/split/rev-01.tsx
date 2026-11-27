// PROTOTYPE design-jam artifact-check-retry
// Direction "List and detail": validators in a list on the left, the selected one's checks on the right, each pane with its own actions.

import { Button, type ButtonProps, Spinner, Tooltip } from "@infrahub/ui";
import { useState } from "react";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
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
} from "../fixtures-v1";
import { PageFrame } from "../page-frame-v1";
import {
  type Outcome,
  type RejectedTask,
  type SimulatedChecks,
  useSimulatedChecks,
} from "../use-simulated-checks-v1";

const PAGE_SIZE = 25;
const SIGNED_OUT = "Sign in to retry checks";
const RUNNING = "Wait for these checks to finish";

const isArtifact = (v: ProtoValidator) => v.kind === "CoreArtifactValidator";
const isRunning = (v: ProtoValidator) => v.state !== "completed";
const failedOf = (v: ProtoValidator) => v.checks.filter(isUnresolved);
const renderingOf = (v: ProtoValidator) => v.checks.filter((c) => c.conclusion === null);
const plural = (n: number, one: string, many: string) =>
  `${formatCount(n)} ${n === 1 ? one : many}`;
const firstLine = (message: string) => message.split("\n")[0] ?? "";
const nameOf = (v: ProtoValidator) => v.definition?.name ?? v.label;

function GuardedButton({ reason, onPress, ...props }: ButtonProps & { reason?: string }) {
  const button = (
    <Button {...props} isDisabledAndFocusable={!!reason} onPress={reason ? undefined : onPress} />
  );
  return reason ? <Tooltip message={reason}>{button}</Tooltip> : button;
}

function StateIcon({ validator }: { validator: ProtoValidator }) {
  if (isRunning(validator)) return <Spinner className="size-4 shrink-0" />;
  return validator.conclusion === "success" ? (
    <Icon icon="mdi:check-circle-outline" className="shrink-0 text-success-strong" />
  ) : (
    <Icon icon="mdi:warning" className="shrink-0 text-danger-strong" />
  );
}

function ListItem({
  validator,
  selected,
  onSelect,
}: {
  validator: ProtoValidator;
  selected: boolean;
  onSelect: () => void;
}) {
  const failed = failedOf(validator).length;
  const rendering = renderingOf(validator).length;
  const meta = isRunning(validator)
    ? rendering > 0
      ? `Rendering ${formatCount(rendering)}`
      : "Running"
    : isArtifact(validator)
      ? failed > 0
        ? `${formatCount(failed)} of ${plural(validator.checks.length, "artifact", "artifacts")} failed`
        : `${plural(validator.checks.length, "artifact", "artifacts")} passed`
      : validator.conclusion === "success"
        ? "Passed"
        : plural(failed, "failure", "failures");
  return (
    <li>
      <button
        type="button"
        aria-current={selected ? "true" : undefined}
        onClick={onSelect}
        className={classNames(
          "flex w-full min-w-0 items-start gap-2 rounded-md px-2 py-2 text-left",
          selected ? "bg-active-surface text-active" : "hover:bg-content-strong"
        )}
      >
        <span className="mt-0.5">
          <StateIcon validator={validator} />
        </span>
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="line-clamp-2 break-all font-medium" title={validator.label}>
            {isArtifact(validator) ? nameOf(validator) : validator.label}
          </span>
          <span
            className={classNames(
              "text-xs tabular-nums",
              failed > 0 && !isRunning(validator) ? "text-danger-strong" : "text-foreground-muted"
            )}
          >
            {meta}
          </span>
        </span>
      </button>
    </li>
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

function CheckRow({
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
        <span className="w-72 min-w-0 shrink-0 truncate" title={check.targetName}>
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
      {showMessage && failed && (
        <div className="pl-6">
          <CodeViewer>{check.message}</CodeViewer>
        </div>
      )}
    </li>
  );
}

function Detail({ validator, sim }: { validator: ProtoValidator; sim: SimulatedChecks }) {
  const failed = failedOf(validator);
  const rendering = renderingOf(validator);
  const running = isRunning(validator);
  const artifact = isArtifact(validator);
  const name = nameOf(validator);
  const reason = !sim.isAuthenticated ? SIGNED_OUT : running ? RUNNING : undefined;
  const [filter, setFilter] = useState<"failed" | "all">(failed.length > 0 ? "failed" : "all");
  const [page, setPage] = useState(0);
  const shown =
    filter === "failed"
      ? validator.checks.filter(
          (c) => isUnresolved(c) || c.conclusion === null || c.retryResult === "passed"
        )
      : [
          ...validator.checks.filter((c) => c.conclusion !== "success"),
          ...validator.checks.filter((c) => c.conclusion === "success"),
        ];
  const pages = Math.max(1, Math.ceil(shown.length / PAGE_SIZE));
  const visible = shown.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const rejections = sim.rejections.filter((r) => r.validatorId === validator.id);

  const retry = (checkIds?: string[]) => {
    const ids = checkIds ?? failed.map((c) => c.id);
    setFilter("failed");
    sim.retryFailed({ validatorId: validator.id, checkIds });
    toast(
      <Alert
        type={ALERT_TYPES.SUCCESS}
        message={`Retrying ${plural(ids.length, "failed artifact", "failed artifacts")} of ${name}`}
      />
    );
  };

  return (
    <div className="flex min-w-0 flex-1 flex-col gap-3 overflow-auto p-4">
      <header className="flex flex-wrap items-start gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="text-foreground-muted text-xs">
            {artifact ? "Artifact definition" : KIND_LABELS[validator.kind]}
          </span>
          <h2 className="flex min-w-0 items-start gap-2 break-all font-semibold text-base">
            <span className="mt-1">
              <StateIcon validator={validator} />
            </span>
            {artifact ? name : validator.label}
          </h2>
          <span className="text-foreground-muted text-xs tabular-nums" aria-live="polite">
            {running
              ? rendering.length > 0
                ? `Rendering ${plural(rendering.length, "artifact", "artifacts")}…`
                : "Checks are running"
              : artifact
                ? `${formatCount(failed.length)} failed of ${plural(validator.checks.length, "artifact", "artifacts")}`
                : `${plural(failed.length, "failure", "failures")}`}
          </span>
        </div>
        {artifact && (
          <div className="flex shrink-0 items-center gap-2">
            <GuardedButton
              size="sm"
              variant="ghost"
              reason={reason}
              onPress={() => sim.runChanged(validator.id)}
            >
              Run changed artifacts again
            </GuardedButton>
            {failed.length > 0 && (
              <GuardedButton
                size="sm"
                variant="outline"
                reason={reason}
                onPress={() => retry()}
                aria-label={`Retry ${plural(failed.length, "failed artifact", "failed artifacts")} of ${name}`}
              >
                <Icon icon="mdi:reload" />
                Retry {formatCount(failed.length)} failed
              </GuardedButton>
            )}
          </div>
        )}
      </header>

      {rejections.map((r) => (
        <RejectionNotice key={r.id} rejection={r} onDismiss={() => sim.dismissRejection(r.id)} />
      ))}

      <div className="flex items-center gap-1" role="group" aria-label="Which checks to show">
        <Button
          size="xs"
          variant={filter === "failed" ? "outline" : "ghost"}
          aria-pressed={filter === "failed"}
          onPress={() => {
            setFilter("failed");
            setPage(0);
          }}
        >
          Failed <span className="tabular-nums">{formatCount(failed.length)}</span>
        </Button>
        <Button
          size="xs"
          variant={filter === "all" ? "outline" : "ghost"}
          aria-pressed={filter === "all"}
          onPress={() => {
            setFilter("all");
            setPage(0);
          }}
        >
          All <span className="tabular-nums">{formatCount(validator.checks.length)}</span>
        </Button>
      </div>

      {visible.length === 0 ? (
        <p className="rounded-md border bg-content p-4 text-foreground-muted">
          {filter === "failed"
            ? "No failed checks. Select All to view every check."
            : "No checks yet."}
        </p>
      ) : (
        <ul className="rounded-md border bg-content">
          {visible.map((check) => (
            <CheckRow
              key={check.id}
              check={check}
              canRetry={artifact}
              retried={check.retryResult !== undefined}
              reason={reason}
              onRetry={() => retry([check.id])}
            />
          ))}
        </ul>
      )}

      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-xs">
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
            {formatCount(Math.min((page + 1) * PAGE_SIZE, shown.length))} of{" "}
            {formatCount(shown.length)}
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
  );
}

export function SplitRev01({
  dataset,
  outcome,
  tabBadge,
  listWidth,
}: {
  dataset: DatasetName;
  outcome: Outcome;
  tabBadge: string;
  listWidth: number;
}) {
  const sim = useSimulatedChecks(dataset, outcome);
  const [selectedId, setSelectedId] = useState<string>();
  const artifacts = sim.validators.filter(isArtifact);
  const others = sim.validators.filter((v) => !isArtifact(v));
  const retryable = artifacts.filter((v) => !isRunning(v) && failedOf(v).length > 0);
  const retryableCount = retryable.reduce((n, v) => n + failedOf(v).length, 0);
  const totalFailed = artifacts.reduce((n, v) => n + failedOf(v).length, 0);
  const selected =
    sim.validators.find((v) => v.id === selectedId) ??
    artifacts.find((v) => failedOf(v).length > 0) ??
    sim.validators[0];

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
      {sim.validators.length === 0 || !selected ? (
        <NoDataFound message="No checks for this proposed change." />
      ) : (
        <div className="flex h-full min-h-0 bg-background text-sm">
          <aside
            aria-label="Checks of this proposed change"
            className="flex shrink-0 flex-col gap-3 overflow-auto border-r p-3"
            style={{ width: listWidth }}
          >
            <div className="flex flex-col gap-2 rounded-md bg-content p-3">
              <p className="font-semibold tabular-nums">
                {totalFailed > 0
                  ? `${plural(totalFailed, "artifact", "artifacts")} failed to render`
                  : "No artifact failed to render"}
              </p>
              {totalFailed > retryableCount && (
                <p className="text-foreground-muted text-xs">
                  {plural(totalFailed - retryableCount, "failure", "failures")} can be retried when
                  the checks of their definition finish.
                </p>
              )}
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
              <GuardedButton
                variant="ghost"
                size="sm"
                reason={!sim.isAuthenticated ? SIGNED_OUT : undefined}
                onPress={sim.runAll}
              >
                Run all checks again
              </GuardedButton>
            </div>

            <nav aria-label="Artifact definitions" className="flex flex-col gap-1">
              <h3 className="px-2 font-semibold text-foreground-muted text-xs">
                Artifact definitions
              </h3>
              <ul className="flex flex-col">
                {artifacts.map((v) => (
                  <ListItem
                    key={v.id}
                    validator={v}
                    selected={v.id === selected.id}
                    onSelect={() => setSelectedId(v.id)}
                  />
                ))}
              </ul>
            </nav>

            {others.length > 0 && (
              <nav aria-label="Other checks" className="flex flex-col gap-1">
                <h3 className="px-2 font-semibold text-foreground-muted text-xs">Other checks</h3>
                <ul className="flex flex-col">
                  {others.map((v) => (
                    <ListItem
                      key={v.id}
                      validator={v}
                      selected={v.id === selected.id}
                      onSelect={() => setSelectedId(v.id)}
                    />
                  ))}
                </ul>
              </nav>
            )}
          </aside>

          <Detail key={selected.id} validator={selected} sim={sim} />
        </div>
      )}
    </PageFrame>
  );
}
