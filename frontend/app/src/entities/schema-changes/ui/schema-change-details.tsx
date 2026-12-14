import { Button } from "@infrahub/ui";
import type { ReactNode } from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { Col } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";
import { pluralize } from "@/shared/utils/string";

import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import {
  formatSchemaChangeVersion,
  getSchemaChangeTitle,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import {
  countApplicationsByType,
  countStepMigrations,
  getDataBranches,
  getSchemaChangeError,
  getStepValidations,
} from "@/entities/schema-changes/domain/rules/schema-change-summary";
import { getFailedValidationPaths } from "@/entities/schema-changes/domain/rules/schema-operation-effect";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { getSourceLabel } from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SchemaChangeOperations } from "@/entities/schema-changes/ui/schema-change-operations";
import { SchemaChangeStatusText } from "@/entities/schema-changes/ui/schema-change-status-text";
import { SchemaChangeSteps } from "@/entities/schema-changes/ui/schema-change-steps";

const STATUS_EDGE: Record<SchemaChangeStatus, string> = {
  [SchemaChangeStatus.APPLIED]: "border-l-success",
  [SchemaChangeStatus.FAILED]: "border-l-danger",
  [SchemaChangeStatus.RUNNING]: "border-l-info",
  [SchemaChangeStatus.STAGED]: "border-l-border-strong",
};

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <dt className="text-foreground-muted text-xs">{term}</dt>
      <dd className="font-medium tabular-nums">{children}</dd>
    </div>
  );
}

function getDataSentence(change: SchemaChangeDetail): string {
  const branches = getDataBranches(change.steps.items);
  if (branches.length === 0) return "No load or merge has run this schema change yet.";
  const last = branches.at(-1);
  const names = branches.length > 1 ? `${branches.slice(0, -1).join(", ")} and ${last}` : last;
  return `Ran on the data of ${names}.`;
}

function getRunsLabel(change: SchemaChangeDetail): string {
  if (change.steps.items.length < change.steps.count) return pluralize(change.steps.count, "step");
  if (change.steps.count === 0) return "None";
  return countApplicationsByType(change.steps.items)
    .map(({ type, count }) => pluralize(count, type.toLowerCase()))
    .join(", ");
}

function SchemaChangeSummary({ change }: { change: SchemaChangeDetail }) {
  const error =
    change.status === SchemaChangeStatus.FAILED ? getSchemaChangeError(change.steps.items) : null;
  const migrationCount = countStepMigrations(change.steps);

  return (
    <section
      aria-labelledby="schema-change-title"
      className={classNames(
        "flex flex-col gap-4 rounded-lg border border-l-4 p-4 sm:p-5",
        STATUS_EDGE[change.status]
      )}
    >
      <div className="flex flex-col gap-1">
        <p className="text-foreground-muted text-xs">
          {change.version === null
            ? "Schema change"
            : `Revision ${formatSchemaChangeVersion(change.version)}`}{" "}
          · <span className="break-all font-mono">{change.name}</span>
        </p>
        <h2 id="schema-change-title" className="text-balance font-semibold text-lg">
          {getSchemaChangeTitle(change)}
        </h2>
        {error && <p className="text-danger text-sm">{error}</p>}
      </div>
      <p className="text-foreground-muted text-sm">{getDataSentence(change)}</p>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
        <Fact term="Status">
          <SchemaChangeStatusText status={change.status} />
        </Fact>
        <Fact term="Created">
          <DateDisplay date={change.created_at} fullTimestamp className="text-sm" />
        </Fact>
        {change.applied_at && (
          <Fact term="Applied">
            <DateDisplay date={change.applied_at} fullTimestamp className="text-sm" />
          </Fact>
        )}
        <Fact term="Operations">{formatNumberDisplay(change.operation_count)}</Fact>
        {migrationCount !== null && (
          <Fact term="Migrations">{formatNumberDisplay(migrationCount)}</Fact>
        )}
        <Fact term="Runs">{getRunsLabel(change)}</Fact>
        <Fact term="Source">{getSourceLabel(change.source)}</Fact>
        {change.parent && (
          <Fact term="Follows">
            <span className="break-all font-mono text-xs">{change.parent.name}</span>
          </Fact>
        )}
      </dl>
    </section>
  );
}

interface SchemaChangeDetailsProps {
  schemaChangeId: string;
  offsetHint: number;
  onShowNewest: () => void;
}

export function SchemaChangeDetails({
  schemaChangeId,
  offsetHint,
  onShowNewest,
}: SchemaChangeDetailsProps) {
  const { data, error, isPending, refetch } = useGetSchemaChange({ schemaChangeId, offsetHint });

  if (isPending) {
    return <LoadingIndicator message="Loading the schema change..." className="p-6" />;
  }

  if (error instanceof SchemaChangeNotFoundError) {
    return (
      <ErrorScreen
        message={
          <Col className="items-center gap-2 text-sm">
            This branch has no schema change with this ID.
            <Button variant="outline" size="xs" onPress={onShowNewest}>
              View the newest schema change
            </Button>
          </Col>
        }
      />
    );
  }

  if (error) {
    return (
      <SchemaChangeLoadFailed
        message={`Could not load the schema change: ${error.message}`}
        onRetry={refetch}
      />
    );
  }

  const { value: change, offset } = data;

  return (
    <div className="flex flex-col gap-6">
      <SchemaChangeSummary change={change} />
      <SchemaChangeOperations
        schemaChangeId={change.id}
        offsetHint={offset}
        failedValidationPaths={getFailedValidationPaths(getStepValidations(change.steps.items))}
      />
      <SchemaChangeSteps schemaChangeId={change.id} offsetHint={offset} steps={change.steps} />
    </div>
  );
}
