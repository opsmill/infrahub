import { Popover, PopoverTrigger, Tooltip } from "@infrahub/ui";
import React from "react";

import { InfoButton } from "@/shared/components/buttons/info-button";
import { Col, Row } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import { DurationDisplay } from "@/shared/components/display/duration-display";
import { Icon } from "@/shared/components/display/icon";
import { LoadFailedScreen } from "@/shared/components/errors/load-failed-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { List } from "@/shared/components/table/list";
import { Badge } from "@/shared/components/ui/badge";
import { Link } from "@/shared/components/ui/link";
import { Pagination } from "@/shared/components/ui/pagination";
import usePagination from "@/shared/hooks/usePagination";
import { formatNumberDisplay } from "@/shared/utils/number";

import { KIND_LABELS } from "@/entities/diff/domain/model/check";
import {
  failedCountOf,
  hasFailedToRun,
  hasId,
  isArtifactValidator,
  isKnownKind,
  isValidatorRunning,
} from "@/entities/diff/domain/rules/check";
import type { CheckItem } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import { useGetValidatorDetails } from "@/entities/diff/ui/queries/get-validator-details.query";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

import { CheckCard } from "./check";
import { ActionsMenu, type ScopeAction } from "./checks-actions";
import { artifactNameOf, NOT_REFRESHED, nameOf, plural, runLabelOf } from "./checks-text";
import type { RunState } from "./use-run-tracker";
import { ValidatorStateIcon } from "./validator";

const INFO_COLUMNS = [
  { name: "id", label: "ID" },
  { name: "display_label", label: "Name" },
  { name: "started_at", label: "Started at" },
  { name: "completed_at", label: "Completed at" },
  { name: "duration", label: "Duration" },
  { name: "conclusion", label: "Conclusion" },
  { name: "state", label: "State" },
];

interface ValidatorInfoProps {
  validator: ValidatorItem;
}

function ValidatorInfo({ validator }: ValidatorInfoProps) {
  const startedAt = validator.started_at?.value;
  const completedAt = validator.completed_at?.value;
  return (
    <PopoverTrigger>
      <InfoButton aria-label={`Details of ${nameOf(validator)}`} />
      <Popover>
        <List
          columns={INFO_COLUMNS}
          row={{
            values: {
              id: validator.id,
              display_label: validator.display_label,
              started_at: startedAt ? <DateDisplay date={startedAt} /> : null,
              completed_at: completedAt ? <DateDisplay date={completedAt} /> : null,
              duration: startedAt ? (
                <DurationDisplay date={startedAt} endDate={completedAt ?? undefined} />
              ) : null,
              conclusion: validator.conclusion?.value,
              state: validator.state?.value,
            },
          }}
        />
      </Popover>
    </PopoverTrigger>
  );
}

interface ValidatorHeaderProps {
  validator: ValidatorItem;
  isStarting: boolean;
  actions: ScopeAction[];
}

function ValidatorHeader({ validator, isStarting, actions }: ValidatorHeaderProps) {
  const objectUrls = useObjectUrls();

  const name = nameOf(validator);
  const failed = failedCountOf(validator);
  const running = isValidatorRunning(validator);
  const definition = isArtifactValidator(validator) ? validator.definition?.node : undefined;
  const definitionLabel = `Open the artifact definition ${definition?.display_label ?? ""}`;
  return (
    <Row className="min-h-12 flex-wrap gap-x-2 gap-y-1 border-b p-2">
      <h2 className="flex min-w-0 flex-1 basis-64 items-center gap-2 font-semibold">
        <ValidatorStateIcon validator={validator} isStarting={isStarting} />
        <span className="min-w-0 wrap-anywhere">{name}</span>
        {running && <span className="sr-only">(running)</span>}
      </h2>
      <Row className="ml-auto min-w-0 flex-wrap justify-end gap-x-2 gap-y-1">
        <span className="min-w-0 truncate text-xs text-foreground-muted tabular-nums">
          {isKnownKind(validator.__typename)
            ? `${KIND_LABELS[validator.__typename]} check`
            : "Check"}
          {running && " · Running…"}
          {!running && isStarting && " · Starting…"}
          {!running &&
            !isStarting &&
            isArtifactValidator(validator) &&
            ` · ${plural(validator.checks.count, "artifact", "artifacts")}`}
        </span>
        {definition?.id && (
          <Tooltip message={definitionLabel}>
            <Link
              to={objectUrls.details("CoreArtifactDefinition", definition.id)}
              aria-label={definitionLabel}
              className="text-subtle-muted hover:text-subtle"
            >
              <Icon icon="mdi:open-in-new" />
            </Link>
          </Tooltip>
        )}
        {failed > 0 && (
          <Badge variant="red" className="shrink-0 tabular-nums">
            {formatNumberDisplay(failed)} failed
          </Badge>
        )}
        <ValidatorInfo validator={validator} />
        <ActionsMenu actions={actions} label={`Actions for ${name}`} />
      </Row>
    </Row>
  );
}

const LOADING = "Loading the latest results…";

interface EmptyChecksProps {
  validator: ValidatorItem;
  isStarting: boolean;
}

function EmptyChecks({ validator, isStarting }: EmptyChecksProps) {
  if (isStarting || isValidatorRunning(validator)) {
    return <NoDataFound title="No results yet" message="The results show here as the run goes." />;
  }
  if (hasFailedToRun(validator)) {
    return (
      <NoDataFound
        title="No result recorded"
        message={`This check failed without recording a result. ${runLabelOf(validator)} in its menu runs it again.`}
      />
    );
  }
  return <NoDataFound message="No checks found." />;
}

interface ValidatorChecksProps {
  validator: ValidatorItem;
  isStarting: boolean;
  runCount: number;
  checkAction: (check: CheckItem) => ScopeAction | undefined;
  runStateOf: (check: CheckItem) => RunState | undefined;
}

function ValidatorChecks({
  validator,
  isStarting,
  runCount,
  checkAction,
  runStateOf,
}: ValidatorChecksProps) {
  const paginationKey = `validator-checks-${validator.id}`;
  const [pagination] = usePagination({ urlKey: paginationKey });
  const running = isValidatorRunning(validator);
  const pageKey = `${pagination?.offset ?? 0}:${pagination?.limit ?? ""}:${runCount}`;
  // After a card action, the page keeps its checks, so the retried check stays where the engineer pressed Retry
  // instead of moving to another page when it passes.
  const [pinned, setPinned] = React.useState<{ pageKey: string; ids: string[] }>();
  const pinnedIds = pinned?.pageKey === pageKey ? pinned.ids : undefined;

  const { isPending, isPlaceholderData, isRefetchError, isRefetching, isFetching, refetch, data } =
    useGetValidatorDetails(
      pinnedIds
        ? { ids: [validator.id], checkIds: pinnedIds }
        : { ids: [validator.id], checksOffset: pagination?.offset, checksLimit: pagination?.limit },
      { isRunning: running, revision: validator.completed_at?.value ?? "" }
    );

  if (isPending) return <LoadingIndicator className="p-4" />;
  if (!data) {
    return (
      <LoadFailedScreen
        message="The checks could not be loaded."
        action={{ label: "Try again", onPress: () => refetch(), isPending: isFetching }}
      />
    );
  }

  const checks = (data.checks.edges ?? []).map((edge) => edge?.node).filter(hasId);
  if (checks.length === 0) {
    return (
      <Col className="gap-0">
        <EmptyChecks validator={validator} isStarting={isStarting} />
        {validator.checks.count > 0 && (
          <Pagination count={validator.checks.count} urlKey={paginationKey} />
        )}
      </Col>
    );
  }

  const position = (check: CheckItem) => {
    const index = pinnedIds?.indexOf(check.id) ?? -1;
    return index === -1 ? checks.length : index;
  };
  const withPinnedPage = (action?: ScopeAction): ScopeAction | undefined =>
    action && {
      ...action,
      // The cards of the previous page or run stay on screen while the next ones load, with out-of-date actions.
      reason:
        action.reason ?? (isPlaceholderData ? LOADING : isRefetchError ? NOT_REFRESHED : undefined),
      onPress: () => {
        if (!pinnedIds) {
          setPinned({ pageKey, ids: checks.map((check) => check.id) });
        }
        action.onPress();
      },
    };

  return (
    <Col className="gap-0">
      {isRefetchError && (
        <RetryNotice
          className="border-t-0 border-b"
          message="The checks of this validator could not be refreshed, so they can be out of date."
          label="Refresh"
          isRetrying={isRefetching}
          onRetry={() => refetch()}
        />
      )}
      <div className="grid min-w-0 grid-cols-1 gap-2 p-2 2xl:grid-cols-2">
        {[...checks]
          .sort((a, b) => position(a) - position(b))
          .map((check) => (
            <CheckCard
              key={check.id}
              check={check}
              artifactName={artifactNameOf(validator)}
              runVerb={isArtifactValidator(validator) ? "Render" : "Run"}
              isRunning={running}
              runState={runStateOf(check)}
              action={withPinnedPage(checkAction(check))}
            />
          ))}
      </div>
      <Pagination count={validator.checks.count} urlKey={paginationKey} />
    </Col>
  );
}

interface ValidatorDetailsProps extends ValidatorChecksProps {
  actions: ScopeAction[];
}

/** `runCount` grows with each run started outside a card, so a page kept after a card action is released. */
export function ValidatorDetails({
  validator,
  runCount,
  isStarting,
  actions,
  checkAction,
  runStateOf,
}: ValidatorDetailsProps) {
  return (
    <section
      className="min-w-0 flex-1 rounded-md bg-content lg:self-start"
      aria-label={nameOf(validator)}
    >
      <ValidatorHeader validator={validator} isStarting={isStarting} actions={actions} />
      <ValidatorChecks
        validator={validator}
        isStarting={isStarting}
        runCount={runCount}
        checkAction={checkAction}
        runStateOf={runStateOf}
      />
    </section>
  );
}
