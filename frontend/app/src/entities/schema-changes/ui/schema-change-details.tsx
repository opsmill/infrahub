import { Button } from "@infrahub/ui";
import type { ReactNode } from "react";

import { Col } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { getSchemaChangeTitle } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { getSourceLabel } from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeOperations } from "@/entities/schema-changes/ui/schema-change-operations";
import { SchemaChangeStatusBadge } from "@/entities/schema-changes/ui/schema-change-status-badge";
import { SchemaChangeSteps } from "@/entities/schema-changes/ui/schema-change-steps";

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <dt className="text-foreground-muted text-xs">{term}</dt>
      <dd className="font-medium text-sm">{children}</dd>
    </div>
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
  const { data, error, isPending } = useGetSchemaChange({ schemaChangeId, offsetHint });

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
    return <ErrorScreen message={`Could not load the schema change: ${error.message}`} />;
  }

  const { value: change, offset } = data;

  return (
    <div className="flex flex-col gap-6">
      <section aria-labelledby="schema-change-title" className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <p className="break-all font-mono text-foreground-muted text-xs">{change.name}</p>
          <h2 id="schema-change-title" className="text-balance font-semibold text-lg">
            {getSchemaChangeTitle(change)}
          </h2>
        </div>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3">
          <Fact term="Status">
            <SchemaChangeStatusBadge status={change.status} />
          </Fact>
          <Fact term="Version">{change.version ?? "None"}</Fact>
          <Fact term="Source">{getSourceLabel(change.source)}</Fact>
          <Fact term="Created">
            <DateDisplay date={change.created_at} fullTimestamp className="text-sm" />
          </Fact>
          <Fact term="Applied">
            {change.applied_at ? (
              <DateDisplay date={change.applied_at} fullTimestamp className="text-sm" />
            ) : (
              "Not applied"
            )}
          </Fact>
          {change.parent && (
            <Fact term="Follows">
              <span className="break-all font-mono text-xs">{change.parent.name}</span>
            </Fact>
          )}
        </dl>
      </section>

      <SchemaChangeOperations schemaChangeId={change.id} offsetHint={offset} />

      <SchemaChangeSteps schemaChangeId={change.id} offsetHint={offset} steps={change.steps} />
    </div>
  );
}
