import { useQueryState } from "nuqs";

import { Col } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ModalConfirm } from "@/shared/components/modals/modal-confirm";
import { QSP } from "@/shared/config/qsp";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useGetValidatorsQuery } from "@/entities/diff/ui/queries/get-validators.query";

import { ChecksCategory } from "./checks-list";
import {
  CATEGORIES,
  checkCountOf,
  failedCountOf,
  nameOf,
  needsAttentionFirst,
  plural,
  type ValidatorItem,
} from "./checks-model";
import { ChecksPies, ChecksSummary } from "./checks-summary";
import { useCheckActions } from "./use-check-actions";
import { ValidatorListItem } from "./validator";
import { ValidatorDetails } from "./validator-details";

const NO_VALIDATORS: ValidatorItem[] = [];

export const Checks = ({ proposedChangeId }: { proposedChangeId: string }) => {
  const { isAuthenticated } = useAuth();
  const [selectedId, setSelectedId] = useQueryState(QSP.VALIDATOR);
  const query = useGetValidatorsQuery({ proposedChangeId });
  const validators = query.data ?? NO_VALIDATORS;
  const actions = useCheckActions({
    proposedChangeId,
    validators,
    isAuthenticated,
    refetchValidators: query.refetch,
  });

  if (query.error) {
    return <ErrorScreen message="The checks of this proposed change could not be loaded." />;
  }

  if (query.isPending) {
    return <LoadingIndicator />;
  }

  const groups = CATEGORIES.map((category) => ({
    category,
    validators: validators.filter((v) => category.kinds.includes(v.__typename)),
  })).filter((group) => group.category.alwaysShown || group.validators.length > 0);
  const ordered = groups.flatMap((group) => needsAttentionFirst(group.validators));
  const selected =
    ordered.find((v) => v.id === selectedId) ??
    ordered.find((v) => failedCountOf(v) > 0) ??
    ordered[0];
  const confirmTotal = actions.confirm.validator ? checkCountOf(actions.confirm.validator) : 0;

  return (
    <div className="grow bg-background text-sm">
      <div data-testid="checks-summary">
        <ChecksPies validators={validators} />
        <ChecksSummary validators={validators} actions={actions} />
      </div>

      {/* Below 1024 px, or at a large zoom, the list sits above the detail so a card keeps room for its Retry. */}
      <div className="flex flex-col gap-3 p-4 pt-0 lg:flex-row lg:items-start">
        <nav
          aria-labelledby="checks-list-heading"
          className="rounded-md bg-content p-2 lg:w-80 lg:shrink-0"
        >
          <Col className="gap-6">
            <h2 id="checks-list-heading" className="sr-only">
              Checks of this proposed change
            </h2>
            {groups.map(({ category, validators: inCategory }) => (
              <ChecksCategory
                key={category.id}
                category={category}
                validators={inCategory}
                selectedId={selected?.id}
                actions={actions.categoryActions(category, inCategory)}
                renderItem={(v) => (
                  <ValidatorListItem
                    key={v.id}
                    validator={v}
                    selected={v.id === selected?.id}
                    onSelect={() => setSelectedId(v.id)}
                    actions={actions.validatorActions(v)}
                  />
                )}
              />
            ))}
          </Col>
        </nav>

        {selected ? (
          <ValidatorDetails
            key={selected.id}
            validator={selected}
            actions={actions.validatorActions(selected)}
            checkAction={(check) => actions.checkAction(selected, check)}
          />
        ) : (
          <section className="flex min-w-0 flex-1 flex-col items-center gap-1 rounded-md bg-content p-8 text-center lg:self-start">
            <p className="font-semibold">No check has run yet for this proposed change</p>
            <p className="text-foreground-muted text-xs">Run all to start the checks.</p>
          </section>
        )}
      </div>

      <ModalConfirm
        isOpen={!!actions.confirm.validator}
        onOpenChange={(open) => !open && actions.confirm.close()}
        isLoading={actions.confirm.isPending}
        title={`Render ${plural(confirmTotal, "artifact", "artifacts")} again?`}
        description={
          <span className="wrap-anywhere">
            This renders the {plural(confirmTotal, "artifact", "artifacts")} of{" "}
            {actions.confirm.validator ? nameOf(actions.confirm.validator) : ""} that this branch
            changes, including those that passed, and replaces their check results. It can take
            several minutes.
          </span>
        }
        confirmLabel={`Render ${plural(confirmTotal, "artifact", "artifacts")}`}
        onConfirm={actions.confirm.run}
      />
    </div>
  );
};
