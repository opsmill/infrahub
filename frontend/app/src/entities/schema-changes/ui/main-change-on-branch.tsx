import { useQuery } from "@tanstack/react-query";

import { SchemaChangeStepStatus } from "@/shared/api/graphql/generated/types";
import { CopyToClipboardButton } from "@/shared/components/buttons/copy-to-clipboard-button";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { BeforeMergeStep } from "@/entities/schema-changes/domain/model/before-merge-result";
import { isStepChecked } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { getDataEffect } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { getMainChangeRunText } from "@/entities/schema-changes/ui/from-main-history-group";
import { useSchemaChangeLink } from "@/entities/schema-changes/ui/hooks/use-schema-change-link";
import { LeftOutOperations } from "@/entities/schema-changes/ui/left-out-operations";
import { getSchemaChangeQueryOptions } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { getDataEffectText } from "@/entities/schema-changes/ui/result-on-main.view";
import {
  formatEnumValue,
  getPreMergeRevisionLabel,
  getStatusLook,
  STATUS_TONE_BADGE,
  STATUS_TONE_SURFACE,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { LoadedMigrationList } from "@/entities/schema-changes/ui/schema-change-migration-list";
import { SchemaChangeOperations } from "@/entities/schema-changes/ui/schema-change-operations";
import { SchemaChangeSummaryFrame } from "@/entities/schema-changes/ui/schema-change-summary";
import { Count, SummaryRow } from "@/entities/schema-changes/ui/schema-change-summary-parts";
import { SchemaChangesBranchProvider } from "@/entities/schema-changes/ui/schema-changes-branch";

/** The name, creation date and status of the schema change, as the default branch stores it. */
function useMainChangeDetail(schemaChangeId: string, mainBranchName: string) {
  return useQuery(getSchemaChangeQueryOptions({ branchName: mainBranchName, schemaChangeId }));
}

interface MainChangeOnBranchProps {
  /** The step of the check that runs the schema change of the default branch on the objects of the branch. */
  step: BeforeMergeStep;
  historical: boolean;
  branchName: string;
  resultId: string;
  mainBranchName: string;
  /** "this branch", or "the branch" where the view belongs to a proposed change. */
  here: string;
}

/**
 * A schema change of the default branch that is not in the branch yet, selected in the history: its
 * card as the default branch stores it, then what the merge would do with it on the objects of the
 * branch, from the step of the check.
 */
export function MainChangeOnBranch({
  step,
  historical,
  resultId,
  branchName,
  mainBranchName,
  here,
}: MainChangeOnBranchProps) {
  const change = step.schema_change;
  const schemaChangeId = change?.id ?? "";
  const detail = useMainChangeDetail(schemaChangeId, mainBranchName);
  const href = useSchemaChangeLink(schemaChangeId, change?.branch ?? mainBranchName);

  const isChecked = isStepChecked(step);
  const read = step.migrations.items.map(({ migration }) => migration);
  const notRead = step.migrations.count - read.length;
  const unassigned = step.migrations.items.filter(({ causes }) => causes.length === 0);
  // An effect added up from part of the migrations would read as the whole.
  const effect = isChecked && notRead === 0 ? getDataEffectText(getDataEffect(read), read) : null;
  const look = getStatusLook(step.status);
  const badgeLook = detail.data ? getStatusLook(detail.data.status) : null;

  return (
    <div className="flex flex-col gap-8">
      <SchemaChangeSummaryFrame
        labelledBy="schema-change-title"
        navigation={null}
        header={
          <>
            {change?.version != null && (
              <span className="order-1 mt-1 shrink-0 rounded-full bg-foreground px-2 py-0.5 font-mono text-xs font-semibold text-content tabular-nums">
                <span className="sr-only">Schema revision </span>
                {formatSchemaChangeVersion(change.version)}
              </span>
            )}
            <h2
              id="schema-change-title"
              title={step.summary}
              className="order-4 line-clamp-2 min-w-0 grow basis-full text-lg leading-7 font-semibold text-pretty break-words outline-none @2xl:order-2 @2xl:basis-0"
            >
              {step.summary}
            </h2>
            {detail.data && badgeLook && (
              <Badge
                variant={STATUS_TONE_BADGE[badgeLook.tone]}
                className="order-2 mt-0.5 shrink-0 gap-1 @2xl:order-3"
              >
                <Icon icon={badgeLook.icon} aria-hidden="true" />
                {formatEnumValue(detail.data.status)}
              </Badge>
            )}
          </>
        }
        meta={
          <>
            {detail.data && (
              <div className="flex min-w-0 items-center gap-0.5 text-xs text-foreground-muted">
                <span className="font-mono wrap-anywhere">{detail.data.name}</span>
                <CopyToClipboardButton
                  data={detail.data.name}
                  aria-label="Copy the schema revision name"
                  className="relative text-foreground-muted before:absolute before:-inset-1.5"
                />
              </div>
            )}
            {detail.error && (
              <SchemaChangeLoadFailed
                message={`Could not load the schema revision from ${mainBranchName}: ${detail.error.message}`}
                onRetry={detail.refetch}
              />
            )}
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-foreground-muted">
              {detail.data && (
                <span className="inline-flex items-center gap-1">
                  Created
                  <DateDisplay
                    date={detail.data.created_at}
                    fullTimestamp
                    containerClassName="inline-flex"
                    className="tabular-nums"
                  />
                </span>
              )}
              {change && <Link to={href}>Open on {mainBranchName}</Link>}
            </div>
          </>
        }
      >
        <ul aria-label="Result of the schema revision" className="flex flex-col divide-y border-t">
          <SummaryRow icon="mdi:source-branch-sync" iconClassName="text-info">
            <span>
              <span className="font-semibold text-info">From {mainBranchName}</span> ·{" "}
              {historical ? (
                "Check again to see if this schema revision still applies."
              ) : (
                <>
                  not in {here} yet{" "}
                  <Explanation label="When it runs">
                    {getMainChangeRunText(here, false)}
                  </Explanation>
                </>
              )}
            </span>
          </SummaryRow>
          <SummaryRow
            icon={look.icon}
            iconClassName={STATUS_TONE_TEXT[look.tone]}
            className={STATUS_TONE_SURFACE[look.tone]}
          >
            <span className="flex min-w-0 grow basis-72 flex-col gap-0.5">
              <span>
                <span className={classNames("font-semibold", STATUS_TONE_TEXT[look.tone])}>
                  {historical && "Last check: "}
                  {getPreMergeRevisionLabel(step.status)}
                </span>{" "}
                on {here}'s objects
                {isChecked && (
                  <span className="text-foreground-muted tabular-nums">
                    {" "}
                    · {pluralize(step.migrations.count, "migration")}
                    {effect && ` · ${effect}`}
                  </span>
                )}
              </span>
              {step.error && <span className="break-words">{step.error}</span>}
              {step.status === SchemaChangeStepStatus.NOT_CHECKED && (
                <span className="text-foreground-muted">
                  The merge would stop at an earlier schema revision.
                </span>
              )}
            </span>
          </SummaryRow>
          {detail.data && (
            <SummaryRow icon="mdi:format-list-bulleted">
              <span className="text-foreground-muted">
                <Count count={detail.data.operation_count} word="operation" />
                {isChecked && (
                  <>
                    {" · "}
                    <Count count={step.migrations.count} word="migration" />
                  </>
                )}
              </span>
            </SummaryRow>
          )}
        </ul>
      </SchemaChangeSummaryFrame>

      <SchemaChangesBranchProvider branchName={mainBranchName}>
        <SchemaChangeOperations
          schemaChangeId={schemaChangeId}
          fromMain={{
            step,
            branchName,
            mainBranchName,
            resultId,
            historical,
            targetLabel: `${here}'s objects`,
          }}
        />
      </SchemaChangesBranchProvider>

      {step.left_out_operations.length > 0 && (
        <LeftOutOperations
          mainBranchName={mainBranchName}
          focusable
          leftOut={step.left_out_operations}
        />
      )}

      {isChecked && (notRead > 0 || unassigned.length > 0) && (
        <section aria-labelledby="main-change-migrations-title" className="flex flex-col gap-2">
          <h2 id="main-change-migrations-title" className="text-base font-semibold">
            Other migrations on {here}'s objects
          </h2>
          <LoadedMigrationList
            label={`${step.summary} on ${here}'s objects`}
            items={unassigned.map(({ migration }) => ({ migration }))}
          />
          {notRead > 0 && (
            <p className="text-xs text-foreground-muted">
              {pluralize(notRead, "more migration")} not shown
            </p>
          )}
        </section>
      )}
    </div>
  );
}
