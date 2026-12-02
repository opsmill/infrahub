import { Tooltip } from "@infrahub/ui";
import { useEffect, useState } from "react";

import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { Badge } from "@/shared/components/ui/badge";
import { Link } from "@/shared/components/ui/link";
import { Pagination } from "@/shared/components/ui/pagination";
import usePagination from "@/shared/hooks/usePagination";

import { isValidatorRunning } from "@/entities/diff/domain/model/check";
import { useGetValidatorDetails } from "@/entities/diff/ui/queries/get-validator-details.query";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";

import { CheckCard } from "./check";
import { ActionsMenu, type ScopeAction } from "./checks-actions";
import {
  type CheckItem,
  checkCountOf,
  failedCountOf,
  formatCount,
  isArtifactValidator,
  isCheckItem,
  KIND_LABELS,
  nameOf,
  plural,
  type ValidatorItem,
} from "./checks-model";
import { ValidatorStateIcon } from "./validator";

export function ValidatorDetails({
  validator,
  actions,
  checkAction,
}: {
  validator: ValidatorItem;
  actions: ScopeAction[];
  checkAction: (check: CheckItem) => ScopeAction | undefined;
}) {
  const paginationKey = `validator-checks-${validator.id}`;
  const [pagination] = usePagination({ urlKey: paginationKey });
  const running = isValidatorRunning(validator);
  const name = nameOf(validator);
  const failed = failedCountOf(validator);
  const total = checkCountOf(validator);
  const definition =
    validator.__typename === "CoreArtifactValidator" ? validator.definition?.node : undefined;
  const offset = pagination?.offset ?? 0;
  const pageKey = `${offset}:${pagination?.limit ?? ""}`;
  // The checks of a page are kept once loaded, so a retried check stays where the engineer pressed Retry instead of
  // moving to another page when it passes.
  const [pinned, setPinned] = useState<{ pageKey: string; ids: string[] }>();
  const pinnedIds = pinned?.pageKey === pageKey ? pinned.ids : undefined;

  const { isPending, error, data } = useGetValidatorDetails(
    pinnedIds
      ? { ids: [validator.id], checkIds: pinnedIds }
      : { ids: [validator.id], checksOffset: offset, checksLimit: pagination?.limit },
    { isRunning: running }
  );

  const checks = (data?.checks.edges ?? []).map((edge) => edge?.node).filter(isCheckItem);
  const loadedIds = checks.map((check) => check.id).join(",");

  useEffect(() => {
    if (!pinnedIds && loadedIds) setPinned({ pageKey, ids: loadedIds.split(",") });
  }, [pinnedIds, loadedIds, pageKey]);

  const position = (check: CheckItem) => {
    const index = pinnedIds?.indexOf(check.id) ?? -1;
    return index === -1 ? checks.length : index;
  };
  const ordered = [...checks].sort((a, b) => position(a) - position(b));

  return (
    <section className="min-w-0 flex-1 rounded-md bg-content lg:self-start" aria-label={name}>
      <Row className="min-h-12 flex-wrap gap-x-2 gap-y-1 border-b p-2">
        <h2 className="flex min-w-0 flex-1 basis-64 items-center gap-2 font-semibold">
          <ValidatorStateIcon validator={validator} />
          <span className="wrap-anywhere min-w-0">{name}</span>
          {running && <span className="sr-only">(running)</span>}
        </h2>
        <Row className="ml-auto min-w-0 flex-wrap justify-end gap-x-2 gap-y-1">
          <span className="min-w-0 truncate text-foreground-muted text-xs tabular-nums">
            {KIND_LABELS[validator.__typename]} check
            {running
              ? " · Running…"
              : isArtifactValidator(validator)
                ? ` · ${plural(total, "artifact", "artifacts")}`
                : ""}
          </span>
          {definition?.id && (
            <Tooltip message={`Open the artifact definition ${definition.display_label ?? ""}`}>
              <Link
                to={getObjectDetailsUrl("CoreArtifactDefinition", definition.id)}
                aria-label={`Open the artifact definition ${definition.display_label ?? ""}`}
                className="text-subtle-muted hover:text-subtle"
              >
                <Icon icon="mdi:open-in-new" />
              </Link>
            </Tooltip>
          )}
          {failed > 0 && (
            <Badge variant="red" className="shrink-0 tabular-nums">
              {formatCount(failed)} failed
            </Badge>
          )}
          <ActionsMenu actions={actions} label={`Actions for ${name}`} />
        </Row>
      </Row>

      {isPending ? (
        <LoadingIndicator className="p-4" />
      ) : error ? (
        <ErrorScreen message="The checks of this validator could not be loaded." />
      ) : ordered.length === 0 ? (
        <NoDataFound message="No checks found." />
      ) : (
        <Col className="gap-0">
          <div className="grid min-w-0 grid-cols-1 gap-2 p-2 2xl:grid-cols-2">
            {ordered.map((check) => (
              <CheckCard
                key={check.id}
                check={check}
                isValidatorRunning={running}
                action={checkAction(check)}
              />
            ))}
          </div>
          <Pagination count={total} urlKey={paginationKey} />
        </Col>
      )}
    </section>
  );
}
