import { Button } from "@infrahub/ui";
import React from "react";

import { SchemaChangeStepStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type {
  BeforeMergeResult,
  BeforeMergeStep,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import { getMainChangesOnBranch } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { getDataEffect } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { useSchemaChangeLink } from "@/entities/schema-changes/ui/hooks/use-schema-change-link";
import { LeftOutOperations } from "@/entities/schema-changes/ui/left-out-operations";
import { SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { getDataEffectText } from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeMigrationList } from "@/entities/schema-changes/ui/schema-change-migration-list";
import { SchemaChangeStatusText } from "@/entities/schema-changes/ui/schema-change-status-text";

function MainChangeVersion({ step }: { step: BeforeMergeStep }) {
  const change = step.schema_change;
  const href = useSchemaChangeLink(change?.id ?? "", change?.branch ?? "");
  if (!change || change.version === null) return null;

  return (
    <Link to={href} className="font-mono">
      {formatSchemaChangeVersion(change.version)}
    </Link>
  );
}

/** The migrations of one step that the result read, ten at a time. */
function StepMigrations({ step, label }: { step: BeforeMergeStep; label: string }) {
  const [page, setPage] = React.useState(1);
  const offset = getOffset(page, SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE);
  const read = step.migrations.items;
  const items = read.slice(offset, offset + SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE);
  const notRead = step.migrations.count - read.length;

  return (
    <>
      <SchemaChangeMigrationList
        label={label}
        count={read.length}
        page={page}
        onPageChange={setPage}
        query={{
          data: { count: read.length, items: items.map(({ migration }) => ({ migration })) },
          error: null,
          refetch: () => {},
        }}
      />
      {notRead > 0 && (
        <p className="text-foreground-muted text-xs">
          {pluralize(notRead, "more migration")} not shown
        </p>
      )}
    </>
  );
}

function MainChangeStep({ step, branchName }: { step: BeforeMergeStep; branchName: string }) {
  const isChecked =
    step.status !== SchemaChangeStepStatus.CONFLICT &&
    step.status !== SchemaChangeStepStatus.NOT_CHECKED;

  return (
    <li className="flex flex-col gap-2">
      <div className="flex flex-wrap items-baseline gap-x-2 text-sm">
        <MainChangeVersion step={step} />
        <span className="min-w-0 grow break-words">{step.summary}</span>
        <SchemaChangeStatusText status={step.status} />
      </div>
      {step.error && <p className="break-words text-danger text-sm">{step.error}</p>}
      {step.left_out_operations.length > 0 && (
        <LeftOutOperations leftOut={step.left_out_operations} />
      )}
      {isChecked &&
        (step.migrations.count > 0 ? (
          <StepMigrations step={step} label={`${step.summary} on ${branchName}`} />
        ) : (
          <p className="text-foreground-muted text-sm">No migration on {branchName}.</p>
        ))}
    </li>
  );
}

interface MainChangesOnBranchProps {
  result: BeforeMergeResult;
  branchName: string;
  mainBranchName: string;
}

/**
 * The schema changes that the default branch made since the branch was created or rebased, which
 * the merge would run on the objects that came from the branch, with the migrations of each.
 */
export function MainChangesOnBranch({
  result,
  branchName,
  mainBranchName,
}: MainChangesOnBranchProps) {
  const [isOpen, setIsOpen] = React.useState(false);
  const detailsId = React.useId();
  const onBranch = getMainChangesOnBranch(result);
  if (onBranch.steps.length === 0) return null;

  const isRefused = onBranch.steps.some(({ status }) => status === SchemaChangeStepStatus.CONFLICT);
  const effect = getDataEffectText(getDataEffect(onBranch.migrations), onBranch.migrations);

  return (
    <div className="flex flex-col gap-2 border-t pt-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
        <span className="inline-flex min-w-0 grow basis-72 items-start gap-1.5">
          <Icon
            icon={isRefused ? "mdi:close-circle-outline" : "mdi:database-arrow-down-outline"}
            aria-hidden="true"
            className={classNames(
              "mt-0.5 size-4 shrink-0",
              STATUS_TONE_TEXT[isRefused ? "danger" : "info"]
            )}
          />
          <span>
            From {mainBranchName}: {pluralize(onBranch.steps.length, "schema change")} would run{" "}
            {pluralize(onBranch.migrationCount, "migration")} on the objects of {branchName}
            {effect && <span className="text-foreground-muted"> · {effect}</span>}
          </span>
        </span>
        <Button
          variant="ghost"
          size="xs"
          className="ml-auto"
          aria-expanded={isOpen}
          aria-controls={detailsId}
          onPress={() => setIsOpen(!isOpen)}
        >
          <Icon icon={isOpen ? "mdi:chevron-up" : "mdi:chevron-down"} aria-hidden="true" />
          {isOpen ? "Hide the migrations" : "View the migrations"}
        </Button>
      </div>
      {isOpen && (
        <div id={detailsId} className="flex flex-col gap-2 pb-1 pl-5">
          <p className="max-w-prose text-pretty text-foreground-muted text-sm">
            The schema changes that {mainBranchName} made since {branchName} was created or last
            rebased. The merge runs their migrations on the objects that come from {branchName},
            before it applies the schema changes of {branchName}.
          </p>
          <ul className="flex flex-col gap-4">
            {onBranch.steps.map((step) => (
              <MainChangeStep key={step.id} step={step} branchName={branchName} />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
