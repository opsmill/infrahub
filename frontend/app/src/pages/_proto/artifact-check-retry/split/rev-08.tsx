// PROTOTYPE design-jam artifact-check-retry
// Direction "List and detail", rev 8: rev 7 with the fixes of the phase 4 review, and only the actions that #11724
// supports. Copied from split rev 7 (not imported), so each revision keeps showing what was reviewed.

import {
  Button,
  type ButtonProps,
  Menu,
  MenuItem,
  MenuTrigger,
  Popover,
  Tooltip,
} from "@infrahub/ui";
import { type CSSProperties, type ReactNode, useEffect, useState } from "react";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
import { CodeViewer } from "@/shared/components/editor/code/code-viewer";
import { ModalConfirm } from "@/shared/components/modals/modal-confirm";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import {
  formatCount,
  isUnresolved,
  KIND_LABELS,
  type ProtoCheck,
  type ProtoValidator,
  type ValidatorKind,
} from "../fixtures-v3";
import type { DatasetName } from "../fixtures-v4";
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
} from "../use-simulated-checks-v6";

const PAGE_SIZE = 10;
/** Rows a category shows before "Show all"; failed and running rows come first, so they stay in view. */
const CATEGORY_ROWS = 5;
const SIGNED_OUT = "Sign in to run checks";
/** #11724 refuses a run of a definition while its previous run has not finished. */
const RUNNING = "Wait for the current run to finish";
const RETRYING = "Wait for the retry to finish";
const NOTHING_FAILED = "Nothing failed";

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
 * A row's menu fades in over 100 ms on hover, because the pointer crosses rows tens of times a day; keyboard focus
 * shows it at once, and its space stays reserved, so nothing moves.
 */
const REVEAL_BASE =
  "opacity-0 transition-opacity duration-100 ease-out motion-reduce:transition-none";
const REVEAL_ITEM =
  "group-hover/item:opacity-100 group-focus-within/item:opacity-100 group-focus-within/item:duration-0";
const REVEAL_CARD =
  "group-hover/card:opacity-100 group-focus-within/card:opacity-100 group-focus-within/card:duration-0";
/** The pointer leaves the row to reach the open menu, so the trigger stays visible while its menu is open. */
const SHOWN_WHILE_OPEN = "has-[[aria-expanded=true]]:opacity-100";
/** Without a pointer that hovers, hidden menus stay visible. */
const SHOWN_ON_TOUCH = "[@media(hover:none)]:opacity-100";
/** A hidden trigger must not open a menu on a tap. */
const INERT_ON_TOUCH = "[@media(hover:none)]:pointer-events-none";
/** Small icon buttons get a 40 px hit area. */
const HIT_AREA = "before:absolute before:-inset-1.5";
const FOCUS_RING = "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring-halo";
const TEXT_LINK = `relative rounded-sm text-accent hover:underline before:absolute before:-inset-y-2 ${FOCUS_RING}`;

/** Every check type that runs once per target, except artifacts, can only run as a whole until #11724 covers it. */
const RUN_KIND_DESCRIPTION: Record<ValidatorKind, string> = {
  CoreArtifactValidator: "Renders the artifacts that this branch changes, as the pipeline does",
  CoreGeneratorValidator: "Runs all generator checks again",
  CoreUserValidator: "Runs all user-defined checks and repository checks again",
  CoreRepositoryValidator: "Runs all repository checks and user-defined checks again",
  CoreDataValidator: "Runs the data integrity check again",
  CoreSchemaValidator: "Runs the schema integrity check again",
};

const started = (message: string) => toast(<Alert type={ALERT_TYPES.INFO} message={message} />);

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

/** Rows that failed or still run, then the rows that passed, each group in the order the API returns them. */
const needsAttentionFirst = (validators: ProtoValidator[]) => [
  ...validators.filter((v) => isRunning(v) || v.conclusion !== "success"),
  ...validators.filter((v) => !isRunning(v) && v.conclusion === "success"),
];

/** Failed checks first, then the rest, as #11735 orders them. */
const failedFirst = (checks: ProtoCheck[]) => [
  ...checks.filter((c) => isUnresolved(c) || c.conclusion === null),
  ...checks.filter((c) => c.conclusion === "success"),
];

/** The tooltip is always mounted and stays silent without a reason, so a button that becomes disabled keeps focus. */
function GuardedButton({ reason, onPress, ...props }: ButtonProps & { reason?: string }) {
  return (
    <Tooltip message={reason}>
      <Button {...props} isDisabledAndFocusable={!!reason} onPress={reason ? undefined : onPress} />
    </Tooltip>
  );
}

type ScopeAction = {
  key: "retry" | "run";
  label: string;
  /** What the action runs, when the label alone does not say it. */
  description?: string;
  /** Why the action is unavailable; shown in place of the description. */
  reason?: string;
  onPress: () => void;
};

/** "Run all" and "Retry failed" in one menu, the same in every place of the list and the detail. */
function ActionsMenu({ actions, label }: { actions: ScopeAction[]; label: string }) {
  return (
    <MenuTrigger>
      <Button size="xs" shape="square" variant="ghost" className={HIT_AREA} aria-label={label}>
        <Icon icon="mdi:dots-vertical" />
      </Button>
      <Popover placement="bottom end">
        <Menu
          disabledKeys={actions.filter((a) => a.reason).map((a) => a.key)}
          onAction={(key) => actions.find((a) => a.key === key)?.onPress()}
        >
          {actions.map((a) => (
            <MenuItem key={a.key} id={a.key} textValue={a.label}>
              <span className="flex flex-col">
                <span className="tabular-nums">{a.label}</span>
                {(a.reason ?? a.description) && (
                  <span className="max-w-64 text-foreground-muted text-xs">
                    {a.reason ?? a.description}
                  </span>
                )}
              </span>
            </MenuItem>
          ))}
        </Menu>
      </Popover>
    </MenuTrigger>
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
    <Icon icon="mdi:check-circle-outline" className="shrink-0 text-base text-success-strong" />
  ) : (
    <Icon icon="mdi:warning" className="shrink-0 text-base text-danger-strong" />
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
    <div className="m-2 mb-0 flex items-start gap-2 rounded-md border border-warning-border bg-warning-surface/60 p-2 text-warning">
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

function CheckCard({ check, action }: { check: ProtoCheck; action?: ScopeAction }) {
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
      <div className="flex items-start gap-2">
        <span className="mt-1.5 flex shrink-0">
          {rendering ? (
            <RunningIcon />
          ) : failed ? (
            <Icon icon="mdi:warning" className="text-base text-danger-strong" />
          ) : (
            <Icon icon="mdi:check-circle-outline" className="text-base text-success-strong" />
          )}
        </span>
        <span className="wrap-anywhere line-clamp-2 min-w-0 flex-1 py-1" title={check.name}>
          {check.targetName}
        </span>
        {rendering && (
          <span className="shrink-0 py-1.5 text-foreground-muted text-xs">Running…</span>
        )}
        {!rendering && check.retryResult && (
          <span
            className={classNames(
              "shrink-0 py-1.5 text-xs",
              failed ? "text-danger" : "text-success"
            )}
          >
            {failed ? "Failed again" : "Passed on retry"}
          </span>
        )}
        {action?.key === "retry" && (
          <GuardedButton
            size="xs"
            variant="outline"
            className="shrink-0"
            reason={action.reason}
            aria-label={`Retry ${check.targetName}`}
            onPress={action.onPress}
          >
            <Icon icon="mdi:reload" />
            Retry
          </GuardedButton>
        )}
        {action?.key === "run" && (
          <div className={classNames("shrink-0", REVEAL_BASE, REVEAL_CARD, SHOWN_ON_TOUCH)}>
            <Tooltip message={action.reason ?? "Run again"}>
              <Button
                size="xs"
                shape="square"
                variant="ghost"
                className={HIT_AREA}
                isDisabledAndFocusable={!!action.reason}
                aria-label={`Run ${check.targetName} again`}
                onPress={action.reason ? undefined : action.onPress}
              >
                <Icon icon="mdi:reload" />
              </Button>
            </Tooltip>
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
            className={TEXT_LINK}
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
}: {
  validator: ProtoValidator;
  selected: boolean;
  onSelect: () => void;
  actions: ScopeAction[];
}) {
  const failed = liveFailedOf(validator).length;
  const rendering = renderingOf(validator).length;
  const name = nameOf(validator);
  return (
    <li
      className={classNames(
        "group/item flex min-w-0 items-center rounded-md pr-1",
        selected
          ? "bg-active-surface text-active"
          : "focus-within:bg-content-strong hover:bg-content-strong"
      )}
    >
      <button
        type="button"
        aria-current={selected ? "true" : undefined}
        onClick={onSelect}
        className={`flex min-h-10 min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-2 text-left ${FOCUS_RING}`}
      >
        <StateIcon validator={validator} />
        <span className="min-w-0 flex-1 truncate font-medium" title={name}>
          {name}
        </span>
        {isRunning(validator) && rendering > 0 ? (
          <span className="shrink-0 text-foreground-muted text-xs tabular-nums">
            {formatCount(rendering)} running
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
      <div
        className={classNames(
          "shrink-0",
          REVEAL_BASE,
          REVEAL_ITEM,
          SHOWN_WHILE_OPEN,
          selected ? SHOWN_ON_TOUCH : INERT_ON_TOUCH
        )}
      >
        <ActionsMenu actions={actions} label={`Actions for ${name}`} />
      </div>
    </li>
  );
}

function CategoryGroup({
  category,
  validators,
  selectedId,
  actions,
  renderItem,
}: {
  category: Category;
  validators: ProtoValidator[];
  selectedId?: string;
  actions: ScopeAction[];
  renderItem: (validator: ProtoValidator) => ReactNode;
}) {
  const [showAll, setShowAll] = useState(false);
  const headingId = `checks-category-${category.id}`;
  const listId = `checks-category-${category.id}-list`;
  const ordered = needsAttentionFirst(validators);
  const hidden = ordered.length - CATEGORY_ROWS;
  const visible =
    showAll || hidden <= 0
      ? ordered
      : ordered.filter((v, i) => i < CATEGORY_ROWS || v.id === selectedId);
  const hiddenFailed = sum(
    ordered.filter((v) => !visible.includes(v)),
    (v) => liveFailedOf(v).length
  );
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-1">
      <div className="flex min-h-8 items-center gap-2 pr-1 pl-2">
        <h3 id={headingId} className="min-w-0 flex-1 truncate font-semibold text-xs">
          {category.label}
        </h3>
        <ActionsMenu actions={actions} label={`Actions for ${category.label}`} />
      </div>
      {validators.length > 0 ? (
        <>
          <ul id={listId} className="flex flex-col">
            {visible.map(renderItem)}
          </ul>
          {hidden > 0 && (
            <button
              type="button"
              aria-expanded={showAll}
              aria-controls={listId}
              className={`mx-2 self-start text-xs tabular-nums ${TEXT_LINK}`}
              onClick={() => setShowAll(!showAll)}
            >
              {showAll ? "Show fewer" : `Show all ${formatCount(ordered.length)}`}
              <span className="sr-only"> {category.label.toLowerCase()}</span>
              {!showAll &&
                hiddenFailed > 0 &&
                ` · ${plural(hiddenFailed, "failed check", "failed checks")} hidden`}
            </button>
          )}
        </>
      ) : (
        <p className="px-2 pb-2 text-foreground-muted text-xs">Not run yet.</p>
      )}
    </section>
  );
}

function Detail({
  validator,
  sim,
  actions,
  stepAction,
}: {
  validator: ProtoValidator;
  sim: SimulatedChecks;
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
  // The order is fixed when the validator opens, so a retried check stays where the engineer pressed Retry.
  const [order] = useState(() => failedFirst(validator.checks).map((c) => c.id));
  const position = (c: ProtoCheck) => {
    const index = order.indexOf(c.id);
    return index === -1 ? order.length : index;
  };
  const checks = [...validator.checks].sort((a, b) => position(a) - position(b));
  const pages = Math.max(1, Math.ceil(checks.length / PAGE_SIZE));
  const visible = checks.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const total = validator.checks.length;
  const kindLabel = KIND_LABELS[validator.kind].toLowerCase();

  return (
    <section className="min-w-0 flex-1 rounded-md bg-content lg:self-start" aria-label={name}>
      <div className="flex min-h-12 flex-wrap items-center gap-x-2 gap-y-1 border-b p-2">
        <h2 className="flex min-w-0 flex-1 basis-64 items-center gap-2 font-semibold">
          <StateIcon validator={validator} />
          <span className="wrap-anywhere min-w-0">{name}</span>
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

          <ActionsMenu actions={actions} label={`Actions for ${name}`} />
        </div>
      </div>

      <div aria-live="polite">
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
      </div>

      <div className="flex flex-col">
        <div className="grid min-w-0 grid-cols-1 gap-2 p-2 2xl:grid-cols-2">
          {visible.map((check) => (
            <CheckCard key={check.id} check={check} action={stepAction(check)} />
          ))}
        </div>
        {pages > 1 && (
          <div className="flex items-center justify-end gap-2 p-2 text-xs">
            <Button
              size="xs"
              variant="ghost"
              isDisabledAndFocusable={page === 0}
              onPress={() => page > 0 && setPage(page - 1)}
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
              isDisabledAndFocusable={page >= pages - 1}
              onPress={() => page < pages - 1 && setPage(page + 1)}
            >
              Next
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}

export function SplitRev08({
  dataset,
  outcome,
  listWidth,
}: {
  dataset: DatasetName | LoadState;
  outcome: Outcome;
  listWidth: number;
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
  const ordered = groups.flatMap((g) => needsAttentionFirst(g.validators));

  const retryable = sim.validators.filter((v) => !isRunning(v) && failedOf(v).length > 0);
  const retryableCount = sum(retryable, (v) => failedOf(v).length);
  const totalFailed = sum(sim.validators, (v) => liveFailedOf(v).length);
  const waitingCount = totalFailed - retryableCount;
  const retrying = sim.validators.filter(
    (v) => tracker.retryingIds.includes(v.id) && retryingOf(v) > 0
  );
  const retryingCount = sum(retrying, retryingOf);
  const retryingText = `Retrying ${plural(retryingCount, "check", "checks")}…`;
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
  // The first selection is kept, so a retry that clears its failures does not move the detail to another row.
  useEffect(() => {
    if (selected && selected.id !== selectedId) setSelectedId(selected.id);
  }, [selected, selectedId]);

  /**
   * Retries what failed among the given validators: an artifact definition retries only its failed artifacts, one
   * request per definition; any other check type can only run as a whole, once per type.
   */
  const retry = (validators: ProtoValidator[], what: string) => {
    const ready = validators.filter((v) => !isRunning(v) && failedOf(v).length > 0);
    const kinds = [...new Set(ready.filter((v) => !isArtifact(v)).map((v) => v.kind))];
    for (const v of ready.filter(isArtifact)) sim.retryFailed(v.id);
    for (const kind of kinds) sim.runKind(kind);
    tracker.track([
      ...ready.filter(isArtifact).map((v) => v.id),
      ...sim.validators.filter((v) => kinds.includes(v.kind)).map((v) => v.id),
    ]);
    started(
      `Retrying ${plural(
        sum(ready, (v) => failedOf(v).length),
        "failed check",
        "failed checks"
      )} ${what}`
    );
  };

  const runKinds = (kinds: ValidatorKind[], message: string) => {
    sim.runIn(kinds);
    started(message);
  };

  /** "Run all" first, as in the summary; "Retry failed" stays in the menu, disabled, when nothing failed. */
  const validatorActions = (v: ProtoValidator): ScopeAction[] => {
    const failed = liveFailedOf(v).length;
    const reason = signedOut ?? (isRunning(v) ? RUNNING : undefined);
    const retryReason = signedOut ?? (failed === 0 ? NOTHING_FAILED : reason);
    const retryLabel = failed > 0 ? `Retry ${formatCount(failed)} failed` : "Retry failed";
    if (!isArtifact(v)) {
      const description = RUN_KIND_DESCRIPTION[v.kind];
      return [
        {
          key: "run",
          label: "Run all",
          description,
          reason,
          onPress: () =>
            runKinds([v.kind], `Running ${KIND_LABELS[v.kind].toLowerCase()} checks again`),
        },
        {
          key: "retry",
          label: retryLabel,
          description,
          reason: retryReason,
          onPress: () => retry([v], `of ${nameOf(v)}`),
        },
      ];
    }
    return [
      {
        key: "run",
        label: "Run all",
        description: `Renders the ${plural(v.checks.length, "artifact", "artifacts")} that this branch changes again, including those that passed`,
        reason,
        onPress: () => setConfirmRunAll(v),
      },
      {
        key: "retry",
        label: retryLabel,
        description: "Renders only the failed artifacts again",
        reason: retryReason,
        onPress: () => retry([v], `of ${nameOf(v)}`),
      },
    ];
  };

  const categoryActions = (category: Category, validators: ProtoValidator[]): ScopeAction[] => {
    const failed = sum(validators, (v) => liveFailedOf(v).length);
    const ready = validators.filter((v) => !isRunning(v) && failedOf(v).length > 0);
    const label = category.label.toLowerCase();
    return [
      {
        key: "run",
        label: "Run all",
        description:
          category.id === "artifacts"
            ? RUN_KIND_DESCRIPTION.CoreArtifactValidator
            : `Runs all ${label} again`,
        reason: signedOut,
        onPress: () => runKinds(category.kinds, `Running all ${label} again`),
      },
      {
        key: "retry",
        label: failed > 0 ? `Retry ${formatCount(failed)} failed` : "Retry failed",
        description:
          failed === 0
            ? undefined
            : category.id === "artifacts"
              ? "Renders only the failed artifacts again"
              : "Runs again each check type that has a failure",
        reason:
          signedOut ?? (failed === 0 ? NOTHING_FAILED : ready.length === 0 ? RUNNING : undefined),
        onPress: () => retry(validators, `in ${label}`),
      },
    ];
  };

  /** Only artifact checks can be run one by one (#11724); a check being retried keeps its button, disabled. */
  const stepAction = (v: ProtoValidator) => (check: ProtoCheck) => {
    if (!isArtifact(v)) return;
    if (check.conclusion === null) {
      if (!tracker.retryingIds.includes(v.id)) return;
      return {
        key: "retry",
        label: "Retry",
        reason: "Wait for this artifact to finish rendering",
        onPress: () => undefined,
      } satisfies ScopeAction;
    }
    const reason = signedOut ?? (isRunning(v) ? RUNNING : undefined);
    if (isUnresolved(check)) {
      return {
        key: "retry",
        label: "Retry",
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
      reason,
      onPress: () => {
        sim.runStepsAgain(v.id, [check.id]);
        started(`Rendering ${check.targetName} again`);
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
        load ? undefined : (
          <Badge className="rounded-full font-medium text-foreground-muted tabular-nums">
            {formatCount(sim.validators.length)}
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
                "mx-4 mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md bg-content px-4 py-3",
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
                {sim.validators.length > 0 && (
                  // One line whose text changes, so the list does not move while the engineer retries checks.
                  <p className="min-h-4 text-foreground-muted text-xs tabular-nums">
                    {retryingCount > 0 && totalFailed > 0
                      ? retryingText
                      : waitingCount > 0
                        ? `${plural(waitingCount, "failure", "failures")} can be retried when ${waitingCount === 1 ? "its check finishes" : "their checks finish"}.`
                        : retryingCount === 0 && retried.length > 0
                          ? `Retried checks: ${formatCount(retried.length - failedAgain)} passed, ${formatCount(failedAgain)} failed again.`
                          : null}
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
                  onPress={() => retry(sim.validators, "of this proposed change")}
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

            {/* Below 1024 px, or at a large zoom, the list sits above the detail so a card keeps room for its Retry. */}
            <div
              className="flex flex-col gap-3 p-4 pt-0 lg:flex-row lg:items-start"
              style={{ "--list-width": `${listWidth}px` } as CSSProperties}
            >
              <nav
                aria-labelledby="checks-list-heading"
                className="flex flex-col gap-6 rounded-md bg-content p-2 lg:w-(--list-width) lg:shrink-0"
              >
                <h2 id="checks-list-heading" className="sr-only">
                  Checks of this proposed change
                </h2>
                {groups.map(({ category, validators }) => (
                  <CategoryGroup
                    key={category.id}
                    category={category}
                    validators={validators}
                    selectedId={selected?.id}
                    actions={categoryActions(category, validators)}
                    renderItem={(v) => (
                      <ListItem
                        key={v.id}
                        validator={v}
                        selected={v.id === selected?.id}
                        onSelect={() => setSelectedId(v.id)}
                        actions={validatorActions(v)}
                      />
                    )}
                  />
                ))}
              </nav>
              {selected ? (
                <Detail
                  key={selected.id}
                  validator={selected}
                  sim={sim}
                  actions={validatorActions(selected)}
                  stepAction={stepAction(selected)}
                />
              ) : (
                <section className="flex min-w-0 flex-1 flex-col items-center gap-1 rounded-md bg-content p-8 text-center lg:self-start">
                  <p className="font-semibold">No check has run yet for this proposed change</p>
                  <p className="text-foreground-muted text-xs">Run all to start the checks.</p>
                </section>
              )}
            </div>

            <ModalConfirm
              isOpen={!!confirmRunAll}
              onOpenChange={(open) => !open && setConfirmRunAll(undefined)}
              title={`Render ${plural(confirmTotal, "artifact", "artifacts")} again?`}
              description={
                <span className="wrap-anywhere">
                  This renders the {plural(confirmTotal, "artifact", "artifacts")} of{" "}
                  {confirmRunAll ? nameOf(confirmRunAll) : ""} that this branch changes, including
                  the {formatCount(confirmPassed)} that passed, and replaces their check results. It
                  can take several minutes.
                </span>
              }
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
