import { Button } from "@infrahub/ui";

import { Col } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { getStepValidations } from "@/entities/schema-changes/domain/rules/schema-change-summary";
import { getFailedValidationPaths } from "@/entities/schema-changes/domain/rules/schema-operation-effect";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SchemaChangeOperations } from "@/entities/schema-changes/ui/schema-change-operations";
import { SchemaChangeSteps } from "@/entities/schema-changes/ui/schema-change-steps";
import { SchemaChangeSummary } from "@/entities/schema-changes/ui/schema-change-summary";

interface SchemaChangeDetailsProps {
  schemaChangeId: string;
  offsetHint: number;
  onShowNewest: () => void;
  /** Whether the history on screen lists the schema change, so selecting it keeps the history in view. */
  isListed: (schemaChangeId: string) => boolean;
  onSelect: (schemaChangeId: string) => void;
}

export function SchemaChangeDetails({
  schemaChangeId,
  offsetHint,
  onShowNewest,
  isListed,
  onSelect,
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
  const failedValidationPaths = getFailedValidationPaths(getStepValidations(change.steps.items));

  return (
    <div className="flex flex-col gap-6">
      <SchemaChangeSummary
        change={change}
        offsetHint={offset}
        isListed={isListed}
        onSelect={onSelect}
        failedValidationPaths={failedValidationPaths}
      />
      <SchemaChangeOperations
        schemaChangeId={change.id}
        offsetHint={offset}
        failedValidationPaths={failedValidationPaths}
      />
      <SchemaChangeSteps schemaChangeId={change.id} offsetHint={offset} steps={change.steps} />
    </div>
  );
}
