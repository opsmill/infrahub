import { useQueryState } from "nuqs";
import React from "react";

import { Col } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { LoadFailedScreen } from "@/shared/components/errors/load-failed-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ModalConfirm } from "@/shared/components/modals/modal-confirm";
import { QSP } from "@/shared/config/qsp";
import { classNames } from "@/shared/utils/common";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { CATEGORIES } from "@/entities/diff/domain/model/check";
import { categoryOf, needsAttentionFirst } from "@/entities/diff/domain/rules/check";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import { useGetLiveValidatorsQuery } from "@/entities/diff/ui/queries/get-validators.query";
import { useLastRunAcceptedAt } from "@/entities/diff/ui/queries/run-check.mutation";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";

import { StateIcon } from "./checks-actions";
import { ChecksCategory, failureCount } from "./checks-category";
import { ChecksPies, ChecksSummary } from "./checks-summary";
import { nameOf } from "./checks-text";
import { useSchemaCheck } from "./pre-merge-summary";
import { useCheckActions } from "./use-check-actions";
import { CheckListItem, ValidatorListItem } from "./validator";
import { ValidatorDetails } from "./validator-details";

const NO_VALIDATORS: ValidatorItem[] = [];

interface ChecksProps {
  sourceBranch?: string;
  destinationBranch?: string;
  proposedChangeId: string;
  isProposedChangeOpen: boolean;
}

export const Checks = ({
  proposedChangeId,
  sourceBranch,
  destinationBranch,
  isProposedChangeOpen,
}: ChecksProps) => {
  const { isAuthenticated } = useAuth();
  const [selectedId, setSelectedId] = useQueryState(QSP.VALIDATOR);
  const lastRequestAt = useLastRunAcceptedAt(proposedChangeId);
  // Counts the runs started from outside a card, which make a page of checks kept after a card action out of date.
  const [runCount, setRunCount] = React.useState(0);
  const query = useGetLiveValidatorsQuery({ proposedChangeId }, lastRequestAt);
  const validators = query.data ?? NO_VALIDATORS;
  const actions = useCheckActions({
    sourceBranch,
    proposedChangeId,
    validators: query.data,
    isAuthenticated,
    isProposedChangeOpen,
    isOutOfDate: query.isRefetchError,
    onRunRequested: (fromCard) => {
      if (!fromCard) setRunCount((count) => count + 1);
    },
  });

  const schema = useSchemaCheck({
    proposedChangeId,
    sourceBranch: sourceBranch ?? "",
    destinationBranch: destinationBranch ?? "",
    isAuthenticated,
    enabled: Boolean(isProposedChangeOpen && sourceBranch && destinationBranch),
  });
  const groups = CATEGORIES.map((category) => {
    const inCategory = needsAttentionFirst(
      validators.filter((v) => categoryOf(v.__typename) === category)
    );
    const items =
      category.id === "system" && schema
        ? schema.tone === "failed" || schema.tone === "running"
          ? [schema, ...inCategory]
          : [...inCategory, schema]
        : inCategory;
    return { category, validators: inCategory, items };
  }).filter((group) => group.category.alwaysShown || group.items.length > 0);
  const ordered = groups.flatMap((group) => group.items);
  const selected =
    ordered.find((v) => v.id === selectedId) ??
    ordered.find((v) => failureCount(v) > 0) ??
    ordered[0];

  // The first selection is written to the URL, so a retry that clears its failures does not move the detail.
  React.useEffect(() => {
    if (!query.isPending && !schema?.loading && selected && selected.id !== selectedId)
      setSelectedId(selected.id);
  }, [query.isPending, schema?.loading, selected, selectedId, setSelectedId]);

  if (query.isPending) return <LoadingIndicator />;
  if (!query.data) {
    return (
      <LoadFailedScreen
        message="The checks of this proposed change could not be loaded."
        action={{ label: "Try again", onPress: () => query.refetch(), isPending: query.isFetching }}
      />
    );
  }

  const confirmName = actions.confirm.validator ? nameOf(actions.confirm.validator) : "";

  return (
    <div className="grow bg-background text-sm">
      {query.isRefetchError && (
        <div className="p-4 pb-0">
          <RetryNotice
            className="rounded-md border-t-0 bg-content"
            message="The checks could not be refreshed, so the results shown can be out of date."
            label="Refresh"
            isRetrying={query.isRefetching}
            onRetry={() => query.refetch()}
          />
        </div>
      )}
      <div data-testid="checks-summary">
        <ChecksPies schema={schema} validators={validators} />
        <ChecksSummary schema={schema} validators={validators} actions={actions} />
      </div>

      {/* Below 1024 px, or at a large zoom, the list sits above the detail so a card keeps room for its Retry. */}
      <Col className="gap-3 p-4 pt-0 lg:flex-row lg:items-start">
        <nav
          aria-labelledby="checks-list-heading"
          className="rounded-md bg-content p-2 lg:w-84 lg:shrink-0"
        >
          <Col className="gap-6">
            <h2 id="checks-list-heading" className="sr-only">
              Checks of this proposed change
            </h2>
            {groups.map(({ category, validators: inCategory, items }) => (
              <ChecksCategory
                key={category.id}
                category={category}
                validators={items}
                selectedId={selected?.id}
                actions={actions.categoryActions(category, inCategory, schema?.tone)}
                renderItem={(v) =>
                  "tone" in v ? (
                    <CheckListItem
                      key={v.id}
                      name="Pre-merge schema checks"
                      selected={selected?.id === v.id}
                      onSelect={() => setSelectedId(v.id)}
                      icon={
                        v.tone === "running" ? (
                          <StateIcon tone="running" />
                        ) : (
                          <Icon
                            icon={v.look.icon}
                            aria-hidden="true"
                            className={classNames(
                              "shrink-0 text-base",
                              STATUS_TONE_TEXT[v.look.tone]
                            )}
                          />
                        )
                      }
                      status={
                        <span
                          className={classNames(
                            "shrink-0 text-xs tabular-nums",
                            v.look.tone === "warning"
                              ? "rounded-md bg-warning-surface px-1.5 py-0.5 font-medium text-warning"
                              : "text-foreground-muted"
                          )}
                        >
                          {v.label}
                        </span>
                      }
                    />
                  ) : (
                    <ValidatorListItem
                      key={v.id}
                      validator={v}
                      isStarting={actions.isStarting(v)}
                      selected={v.id === selected?.id}
                      onSelect={() => setSelectedId(v.id)}
                      actions={actions.validatorActions(v)}
                    />
                  )
                }
              />
            ))}
          </Col>
        </nav>

        {selected && "tone" in selected ? (
          selected.details
        ) : selected ? (
          <ValidatorDetails
            key={selected.id}
            validator={selected}
            runCount={runCount}
            isStarting={actions.isStarting(selected)}
            actions={actions.validatorActions(selected)}
            checkAction={(check) => actions.checkAction(selected, check)}
            runStateOf={(check) => actions.runStateOf(selected, check)}
          />
        ) : (
          <section className="min-w-0 flex-1 rounded-md bg-content lg:self-start">
            <NoDataFound
              title="No results yet"
              message="The results of each check show here once it runs."
            />
          </section>
        )}
      </Col>

      <ModalConfirm
        isOpen={!!actions.confirm.validator}
        onOpenChange={(open) => !open && actions.confirm.close()}
        isLoading={actions.confirm.isPending}
        title="Render these artifacts again?"
        description={
          <span className="wrap-anywhere">
            This renders again the artifacts of {confirmName} that this branch changes, including
            those that passed, and replaces their check results. It can take several minutes.
          </span>
        }
        confirmLabel="Render artifacts"
        onConfirm={actions.confirm.run}
      />
    </div>
  );
};
