// PROTOTYPE design-jam artifact-check-retry
// Direction "List and detail", rev 4: the list grouped by category, "Run all" and "Retry failed" at every scope, a
// summary of the failures of every check type, and the tab renamed "CI Pipeline" (user's notes of 2026-12-02).
// Copied from split rev 3 (not imported), so each revision keeps showing what was reviewed.

import {
  Button,
  type ButtonProps,
  Menu,
  MenuItem,
  MenuTrigger,
  Popover,
  Tooltip,
} from "@infrahub/ui";
import { type ReactNode, useState } from "react";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
import { CodeViewer } from "@/shared/components/editor/code/code-viewer";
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
} from "../fixtures-v3";
import { PageFrame } from "../page-frame-v2";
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
  hasSteps,
  type Outcome,
  type RejectedTask,
  type SimulatedChecks,
  useSimulatedChecks,
} from "../use-simulated-checks-v5";

export const ROW_ACTIONS = ["On hover", "Always shown", "In a menu"] as const;
export type RowActions = (typeof ROW_ACTIONS)[number];

const PAGE_SIZE = 10;
const SIGNED_OUT = "Sign in to run checks";
const RUNNING = "Wait for this check to finish";
const RETRYING = "Wait for the retry to finish";

type Category = { id: string; label: string; kinds: ValidatorKind[]; alwaysShown?: boolean };

/** Data, schema and repository checks run for every proposed change, so only their category is always listed. */
const CATEGORIES: Category[] = [
  { id: "artifacts", label: "Artifacts", kinds: ["CoreArtifactValidator"] },
  { id: "generators", label: "Generators", kinds: ["CoreGeneratorValidator"] },
  { id: "user", label: "User-defined checks", kinds: ["CoreUserValidator"] },
  {
    id: "system",
    label: "System checks",
    kinds: ["CoreDataValidator", "CoreSchemaValidator", "CoreRepositoryValidator"],
    alwaysShown: true,
  },
];

/**
 * Hover reveals fade in 100 ms because the pointer crosses rows tens of times a day; keyboard focus shows them at
 * once, and the opacity change keeps their space, so nothing moves.
 */
const REVEAL_BASE =
  "opacity-0 transition-opacity duration-100 ease-out motion-reduce:transition-none";
const REVEAL_ITEM =
  "group-hover/item:opacity-100 group-focus-within/item:opacity-100 group-focus-within/item:duration-0";
const REVEAL_HEADER =
  "group-hover/header:opacity-100 group-focus-within/header:opacity-100 group-focus-within/header:duration-0";
const REVEAL_CARD =
  "group-hover/card:opacity-100 group-focus-within/card:opacity-100 group-focus-within/card:duration-0";
/** Without a pointer that hovers, revealed actions stay visible. */
const SHOWN_ON_TOUCH = "[@media(hover:none)]:opacity-100";

const started = (message: string) => toast(<Alert type={ALERT_TYPES.SUCCESS} message={message} />);

const isArtifact = (v: ProtoValidator) => v.kind === "CoreArtifactValidator";
const isRunning = (v: ProtoValidator) => v.state !== "completed";
const failedOf = (v: ProtoValidator) => v.checks.filter(isUnresolved);
/** A check without steps runs as a whole, so its failures are out of date while it runs. */
const liveFailedOf = (v: ProtoValidator) => (!hasSteps(v) && isRunning(v) ? [] : failedOf(v));
const renderingOf = (v: ProtoValidator) => v.checks.filter((c) => c.conclusion === null);
/** What a retry is running: the steps that run again, or the failures of a check without steps. */
const retryingOf = (v: ProtoValidator) =>
  hasSteps(v) ? renderingOf(v).length : isRunning(v) ? failedOf(v).length : 0;
const nameOf = (v: ProtoValidator) => v.definition?.name ?? bareName(v.label);
const sum = (validators: ProtoValidator[], fn: (v: ProtoValidator) => number) =>
  validators.reduce((n, v) => n + fn(v), 0);
const plural = (n: number, one: string, many: string) =>
  `${formatCount(n)} ${n === 1 ? one : many}`;
const firstLine = (message: string) => message.split("\n")[0] ?? "";
const stepNoun = (v: ProtoValidator): [string, string] =>
  isArtifact(v) ? ["artifact", "artifacts"] : ["target", "targets"];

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

type ScopeAction = {
  key: "retry" | "run";
  label: string;
  ariaLabel: string;
  reason?: string;
  onPress: () => void;
};

/** The same actions in each place of the list and the detail: as buttons, or in a menu. */
function ActionButtons({
  actions,
  inMenu,
  menuLabel,
}: {
  actions: ScopeAction[];
  inMenu?: boolean;
  menuLabel: string;
}) {
  if (actions.length === 0) return null;
  if (inMenu) {
    return (
      <MenuTrigger>
        <Button size="xs" shape="square" variant="ghost" aria-label={menuLabel}>
          <Icon icon="mdi:dots-vertical" />
        </Button>
        <Popover placement="bottom end">
          <Menu
            disabledKeys={actions.filter((a) => a.reason).map((a) => a.key)}
            onAction={(key) => actions.find((a) => a.key === key)?.onPress()}
          >
            {actions.map((a) => (
              <MenuItem key={a.key} id={a.key} textValue={a.label} aria-label={a.ariaLabel}>
                <span className="flex flex-col">
                  <span>{a.label}</span>
                  {a.reason && <span className="text-foreground-muted text-xs">{a.reason}</span>}
                </span>
              </MenuItem>
            ))}
          </Menu>
        </Popover>
      </MenuTrigger>
    );
  }
  return (
    <div className="flex shrink-0 items-center gap-1">
      {actions.map((a) => (
        <GuardedButton
          key={a.key}
          size="xs"
          variant={a.key === "run" ? "outline" : "ghost"}
          reason={a.reason}
          aria-label={a.ariaLabel}
          className="pointer-events-auto"
          onPress={a.onPress}
        >
          {a.label}
        </GuardedButton>
      ))}
    </div>
  );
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
  actionLabel,
  actionReason,
  onAction,
  onDismiss,
}: {
  rejection: RejectedTask;
  actionLabel: string;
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
            {actionLabel}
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
  action,
  mode,
}: {
  check: ProtoCheck;
  action?: ScopeAction;
  mode: RowActions;
}) {
  const [showMessage, setShowMessage] = useState(false);
  const failed = isUnresolved(check);
  const rendering = check.conclusion === null;
  return (
    <div
      className={classNames(
        "group/card flex min-w-0 flex-col gap-1 rounded-md border border-l-4 bg-content-muted p-2",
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
        {rendering && <span className="shrink-0 text-foreground-muted text-xs">Running…</span>}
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
        {action && (
          <div
            className={classNames(
              "shrink-0",
              mode === "On hover" && `${REVEAL_BASE} ${REVEAL_CARD} ${SHOWN_ON_TOUCH}`
            )}
          >
            <ActionButtons
              actions={[action]}
              inMenu={mode === "In a menu"}
              menuLabel={`Actions for ${check.targetName}`}
            />
          </div>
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

function ListItem({
  validator,
  selected,
  onSelect,
  actions,
  mode,
}: {
  validator: ProtoValidator;
  selected: boolean;
  onSelect: () => void;
  actions: ScopeAction[];
  mode: RowActions;
}) {
  const failed = liveFailedOf(validator).length;
  const rendering = renderingOf(validator).length;
  const name = nameOf(validator);
  return (
    <li
      className={classNames(
        "group/item relative flex min-w-0 items-center rounded-md",
        selected
          ? "bg-active-surface text-active"
          : "focus-within:bg-content-strong hover:bg-content-strong"
      )}
    >
      <button
        type="button"
        aria-current={selected ? "true" : undefined}
        onClick={onSelect}
        className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-2 text-left"
      >
        <StateIcon validator={validator} />
        <span className="min-w-0 flex-1 truncate font-medium" title={name}>
          {name}
        </span>
        {isRunning(validator) && rendering > 0 ? (
          <span className="shrink-0 text-foreground-muted text-xs tabular-nums">
            {formatCount(rendering)}…<span className="sr-only"> running</span>
          </span>
        ) : (
          failed > 0 && (
            <Badge variant="red" className="shrink-0 tabular-nums">
              {formatCount(failed)}
              <span className="sr-only"> failed</span>
            </Badge>
          )
        )}
        {isRunning(validator) && rendering === 0 && <span className="sr-only">(running)</span>}
      </button>
      {mode === "On hover" ? (
        <div
          className={classNames(
            "pointer-events-none absolute inset-y-0 right-0 flex items-center rounded-r-md bg-linear-to-r from-transparent to-24% pr-1 pl-8",
            selected ? "to-active-surface" : "to-content-strong",
            REVEAL_BASE,
            REVEAL_ITEM,
            selected && SHOWN_ON_TOUCH
          )}
        >
          <ActionButtons actions={actions} menuLabel={`Actions for ${name}`} />
        </div>
      ) : (
        <div className="shrink-0 pr-1">
          <ActionButtons
            actions={actions}
            inMenu={mode === "In a menu"}
            menuLabel={`Actions for ${name}`}
          />
        </div>
      )}
    </li>
  );
}

function CategoryGroup({
  category,
  validators,
  actions,
  children,
}: {
  category: Category;
  validators: ProtoValidator[];
  actions: ScopeAction[];
  children: ReactNode;
}) {
  const headingId = `checks-category-${category.id}`;
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-1">
      <div className="flex min-h-8 flex-wrap items-center gap-x-2 gap-y-1 px-2">
        <h3 id={headingId} className="flex-1 whitespace-nowrap font-semibold text-xs">
          {category.label}
        </h3>
        <div className="ml-auto">
          <ActionButtons actions={actions} menuLabel={`Actions for ${category.label}`} />
        </div>
      </div>
      {validators.length > 0 ? (
        <ul className="flex flex-col">{children}</ul>
      ) : (
        <p className="px-2 pb-2 text-foreground-muted text-xs">Not run yet.</p>
      )}
    </section>
  );
}

function Detail({
  validator,
  sim,
  mode,
  actions,
  stepAction,
}: {
  validator: ProtoValidator;
  sim: SimulatedChecks;
  mode: RowActions;
  actions: ScopeAction[];
  stepAction: (check: ProtoCheck) => ScopeAction | undefined;
}) {
  const [page, setPage] = useState(0);
  const failed = liveFailedOf(validator);
  const rendering = renderingOf(validator);
  const running = isRunning(validator);
  const name = nameOf(validator);
  const [one, many] = stepNoun(validator);
  const rejections = sim.rejections.filter((r) => r.validatorId === validator.id);
  const checks = failedFirst(validator.checks);
  const pages = Math.max(1, Math.ceil(checks.length / PAGE_SIZE));
  const visible = checks.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const total = validator.checks.length;
  const kindLabel = KIND_LABELS[validator.kind].toLowerCase();

  return (
    <section className="min-w-0 flex-1 self-start rounded-md bg-content" aria-label={name}>
      <div className="group/header flex min-h-11 flex-wrap items-center gap-x-2 gap-y-1 border-b p-2">
        <h2 className="flex min-w-48 flex-1 items-center gap-2 font-semibold">
          <StateIcon validator={validator} />
          <span className="min-w-0 truncate" title={name}>
            {name}
          </span>
          {running && <span className="sr-only">(running)</span>}
        </h2>

        <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-x-2 gap-y-1">
          <span className="min-w-0 truncate text-foreground-muted text-xs tabular-nums">
            {KIND_LABELS[validator.kind]} check
            {running && rendering.length > 0
              ? ` · Running ${plural(rendering.length, one, many)}…`
              : running
                ? " · Running…"
                : hasSteps(validator)
                  ? ` · ${plural(total, one, many)}`
                  : ""}
          </span>
          {failed.length > 0 && (
            <Badge variant="red" className="shrink-0 tabular-nums">
              {formatCount(failed.length)} failed
            </Badge>
          )}

          <div
            className={classNames(
              "shrink-0",
              mode === "On hover" && `${REVEAL_BASE} ${REVEAL_HEADER} ${SHOWN_ON_TOUCH}`
            )}
          >
            <ActionButtons
              actions={actions}
              inMenu={mode === "In a menu"}
              menuLabel={`Actions for ${name}`}
            />
          </div>
        </div>
      </div>

      {rejections.map((r) => (
        <RejectionNotice
          key={r.id}
          rejection={r}
          actionLabel={`Run ${kindLabel} checks again`}
          actionReason={!sim.isAuthenticated ? SIGNED_OUT : undefined}
          onAction={() => {
            sim.dismissRejection(r.id);
            sim.runKind(validator.kind);
            started(`Running the ${kindLabel} checks again`);
          }}
          onDismiss={() => sim.dismissRejection(r.id)}
        />
      ))}

      <div className="flex flex-col">
        <div className="grid min-w-0 grid-cols-1 gap-2 p-2 2xl:grid-cols-2">
          {visible.map((check) => (
            <CheckCard key={check.id} check={check} action={stepAction(check)} mode={mode} />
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
    </section>
  );
}

export function SplitRev04({
  dataset,
  outcome,
  tabBadge,
  listWidth,
  rowActions,
}: {
  dataset: DatasetName | LoadState;
  outcome: Outcome;
  tabBadge: string;
  listWidth: number;
  rowActions: RowActions;
}) {
  const [load, reload] = useLoadState(dataset);
  const sim = useSimulatedChecks(isLoadState(dataset) ? "Worst case" : dataset, outcome);
  const tracker = useRetryTracker(sim.validators);
  const [selectedId, setSelectedId] = useState<string>();
  const [confirmRunAll, setConfirmRunAll] = useState<ProtoValidator>();
  const signedOut = !sim.isAuthenticated ? SIGNED_OUT : undefined;

  const kinds = [...new Set(sim.validators.map((v) => v.kind))];
  const groups = CATEGORIES.map((category) => ({
    category,
    validators: sim.validators.filter((v) => category.kinds.includes(v.kind)),
  })).filter((g) => g.category.alwaysShown || g.validators.length > 0);
  const ordered = groups.flatMap((g) => g.validators);

  const retryable = sim.validators.filter((v) => !isRunning(v) && failedOf(v).length > 0);
  const retryableCount = sum(retryable, (v) => failedOf(v).length);
  const totalFailed = sum(sim.validators, (v) => liveFailedOf(v).length);
  const waitingCount = totalFailed - retryableCount;
  const retrying = sim.validators.filter(
    (v) => tracker.retryingIds.includes(v.id) && retryingOf(v) > 0
  );
  const retryingCount = sum(retrying, retryingOf);
  const retryingText = `Retrying ${plural(retryingCount, "check", "checks")} in ${plural(retrying.length, "validator", "validators")}…`;
  const retried = sim.validators.flatMap((v) => v.checks).filter((c) => c.retryResult);
  const failedAgain = retried.filter((c) => c.retryResult === "failed").length;
  const failedByCategory = groups
    .map((g) => ({
      label: g.category.label,
      count: sum(g.validators, (v) => liveFailedOf(v).length),
    }))
    .filter((g) => g.count > 0);

  const selected =
    ordered.find((v) => v.id === selectedId) ??
    ordered.find((v) => liveFailedOf(v).length > 0) ??
    ordered[0];

  const retry = (validators: ProtoValidator[], what: string) => {
    const count = sum(validators, (v) => failedOf(v).length);
    for (const v of validators) sim.retryFailed(v.id);
    tracker.track(validators.map((v) => v.id));
    started(`Retrying ${plural(count, "failed check", "failed checks")} ${what}`);
  };

  const runValidator = (v: ProtoValidator) => {
    if (isArtifact(v)) {
      setConfirmRunAll(v);
      return;
    }
    if (hasSteps(v)) sim.runStepsAgain(v.id);
    else sim.runAgain(v.id);
    started(`Running ${nameOf(v)} again`);
  };

  const validatorActions = (v: ProtoValidator): ScopeAction[] => {
    const failed = liveFailedOf(v).length;
    const reason = signedOut ?? (isRunning(v) ? RUNNING : undefined);
    const name = nameOf(v);
    const [one, many] = stepNoun(v);
    const actions: ScopeAction[] = [];
    if (failed > 0) {
      actions.push({
        key: "retry",
        label: "Retry failed",
        ariaLabel: `Retry ${plural(failed, "failed check", "failed checks")} of ${name}`,
        reason,
        onPress: () => retry([v], `of ${name}`),
      });
    }
    actions.push({
      key: "run",
      label: "Run all",
      ariaLabel: hasSteps(v)
        ? `Run all ${plural(v.checks.length, one, many)} of ${name}`
        : `Run ${name} again`,
      reason,
      onPress: () => runValidator(v),
    });
    return actions;
  };

  const categoryActions = (category: Category, validators: ProtoValidator[]): ScopeAction[] => {
    const failed = sum(validators, (v) => liveFailedOf(v).length);
    const ready = validators.filter((v) => !isRunning(v) && failedOf(v).length > 0);
    const label = category.label.toLowerCase();
    const actions: ScopeAction[] = [];
    if (failed > 0) {
      actions.push({
        key: "retry",
        label: "Retry failed",
        ariaLabel: `Retry ${plural(failed, "failed check", "failed checks")} in ${label}`,
        reason: signedOut ?? (ready.length === 0 ? RUNNING : undefined),
        onPress: () => retry(ready, `in ${label}`),
      });
    }
    actions.push({
      key: "run",
      label: "Run all",
      ariaLabel: `Run all ${label} again`,
      reason: signedOut,
      onPress: () => {
        sim.runIn(category.kinds);
        started(`Running all ${label} again`);
      },
    });
    return actions;
  };

  const stepAction = (v: ProtoValidator) => (check: ProtoCheck) => {
    if (!hasSteps(v) || check.conclusion === null) return;
    const reason = signedOut ?? (isRunning(v) ? RUNNING : undefined);
    if (isUnresolved(check)) {
      return {
        key: "retry",
        label: "Retry",
        ariaLabel: `Retry ${check.targetName}`,
        reason,
        onPress: () => {
          sim.retryFailed(v.id, [check.id]);
          tracker.track([v.id]);
          started(`Retrying ${check.targetName}`);
        },
      } satisfies ScopeAction;
    }
    return {
      key: "run",
      label: "Run again",
      ariaLabel: `Run ${check.targetName} again`,
      reason,
      onPress: () => {
        sim.runStepsAgain(v.id, [check.id]);
        started(`Running ${check.targetName} again`);
      },
    } satisfies ScopeAction;
  };

  const confirmTotal = confirmRunAll?.checks.length ?? 0;
  const confirmPassed = confirmRunAll
    ? confirmRunAll.checks.filter((c) => c.conclusion === "success").length
    : 0;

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

            <div
              className={classNames(
                "mx-4 mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md bg-content p-3",
                sim.validators.length === 0 && "mt-4"
              )}
            >
              <div className="min-w-72 flex-1">
                {sim.validators.length === 0 ? (
                  <p className="font-semibold">No check has run yet</p>
                ) : totalFailed > 0 ? (
                  <p className="font-semibold tabular-nums">
                    {plural(totalFailed, "check", "checks")} failed
                  </p>
                ) : retryingCount > 0 ? (
                  <p className="font-semibold tabular-nums">{retryingText}</p>
                ) : (
                  <p className="font-semibold">No check failed</p>
                )}
                {failedByCategory.length > 0 && (
                  <p className="text-foreground-muted text-xs tabular-nums">
                    {failedByCategory.map((g) => `${g.label}: ${formatCount(g.count)}`).join(" · ")}
                  </p>
                )}
                {retryingCount > 0 && totalFailed > 0 && (
                  <p className="text-foreground-muted text-xs tabular-nums">{retryingText}</p>
                )}
                {waitingCount > 0 && (
                  <p className="text-foreground-muted text-xs tabular-nums">
                    {plural(waitingCount, "failure", "failures")} can be retried when{" "}
                    {waitingCount === 1 ? "its check finishes" : "their checks finish"}.
                  </p>
                )}
                {retryingCount === 0 && retried.length > 0 && (
                  <p className="text-foreground-muted text-xs tabular-nums">
                    Retried checks: {formatCount(retried.length - failedAgain)} passed,{" "}
                    {formatCount(failedAgain)} failed again.
                  </p>
                )}
                {signedOut && <p className="text-foreground-muted text-xs">{signedOut}.</p>}
              </div>
              {(totalFailed > 0 || retryingCount > 0) && (
                <GuardedButton
                  variant="outline"
                  size="sm"
                  className="min-w-40"
                  reason={
                    signedOut ??
                    (retryableCount === 0 ? (retryingCount > 0 ? RETRYING : RUNNING) : undefined)
                  }
                  aria-label={
                    retryableCount > 0
                      ? `Retry ${plural(retryableCount, "failed check", "failed checks")}`
                      : undefined
                  }
                  onPress={() => {
                    sim.retryAllFailed();
                    tracker.track(retryable.map((v) => v.id));
                    started(
                      `Retrying ${plural(retryableCount, "failed check", "failed checks")} in ${plural(retryable.length, "validator", "validators")}`
                    );
                  }}
                >
                  {retryableCount === 0 && retryingCount > 0 ? (
                    <>
                      <RunningIcon />
                      Retrying…
                    </>
                  ) : (
                    <>
                      <Icon icon="mdi:reload" />
                      Retry {formatCount(retryableCount || totalFailed)} failed
                    </>
                  )}
                </GuardedButton>
              )}
              <GuardedButton
                variant="primary"
                size="sm"
                reason={signedOut}
                aria-label="Run all checks again"
                onPress={() => {
                  sim.runAll();
                  started("Running all checks again");
                }}
              >
                <Icon icon="mdi:play" />
                Run all
              </GuardedButton>
            </div>

            <div className="flex items-start gap-3 p-4 pt-0">
              <nav
                aria-label="Checks of this proposed change"
                className="flex shrink-0 flex-col gap-3 rounded-md bg-content p-2"
                style={{ width: listWidth }}
              >
                {groups.map(({ category, validators }) => (
                  <CategoryGroup
                    key={category.id}
                    category={category}
                    validators={validators}
                    actions={categoryActions(category, validators)}
                  >
                    {validators.map((v) => (
                      <ListItem
                        key={v.id}
                        validator={v}
                        selected={v.id === selected?.id}
                        onSelect={() => setSelectedId(v.id)}
                        actions={validatorActions(v)}
                        mode={rowActions}
                      />
                    ))}
                  </CategoryGroup>
                ))}
              </nav>
              {selected ? (
                <Detail
                  key={selected.id}
                  validator={selected}
                  sim={sim}
                  mode={rowActions}
                  actions={validatorActions(selected)}
                  stepAction={stepAction(selected)}
                />
              ) : (
                <section className="flex min-w-0 flex-1 flex-col items-center gap-1 self-start rounded-md bg-content p-8 text-center">
                  <p className="font-semibold">No check has run yet for this proposed change</p>
                  <p className="text-foreground-muted text-xs">Run all to start the checks.</p>
                </section>
              )}
            </div>

            <ModalConfirm
              isOpen={!!confirmRunAll}
              onOpenChange={(open) => !open && setConfirmRunAll(undefined)}
              title={`Render all ${plural(confirmTotal, "artifact", "artifacts")} of ${confirmRunAll ? nameOf(confirmRunAll) : ""} again?`}
              description={`This renders every artifact of the definition again, including the ${formatCount(confirmPassed)} that passed, and replaces their check results. It can take several minutes.`}
              confirmLabel={`Render ${plural(confirmTotal, "artifact", "artifacts")}`}
              onConfirm={() => {
                if (!confirmRunAll) return;
                sim.runStepsAgain(confirmRunAll.id);
                started(
                  `Rendering ${plural(confirmTotal, "artifact", "artifacts")} of ${nameOf(confirmRunAll)} again`
                );
                setConfirmRunAll(undefined);
              }}
            />
          </>
        )}
      </div>
    </PageFrame>
  );
}
