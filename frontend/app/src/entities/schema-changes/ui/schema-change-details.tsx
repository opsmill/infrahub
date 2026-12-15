import { Button } from "@infrahub/ui";
import type { ReactNode } from "react";

import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { getStepValidations } from "@/entities/schema-changes/domain/rules/schema-change-summary";
import { getFailedValidationPaths } from "@/entities/schema-changes/domain/rules/schema-operation-effect";
import { useGetSchemaChange } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SchemaChangeOperations } from "@/entities/schema-changes/ui/schema-change-operations";
import { SchemaChangeSteps } from "@/entities/schema-changes/ui/schema-change-steps";
import {
  SchemaChangeSummary,
  SchemaChangeSummaryFrame,
} from "@/entities/schema-changes/ui/schema-change-summary";

interface SchemaChangeDetailsProps {
  schemaChangeId: string;
  onShowNewest: () => void;
  onSelect: (schemaChangeId: string) => void;
  /** Whether the title takes the focus once the schema change shows, as after a move to it. */
  isTitleFocused: boolean;
  /** The control that moves to the newer or the older schema change, which every state shows. */
  navigation: ReactNode;
}

export function SchemaChangeDetails({
  schemaChangeId,
  onShowNewest,
  onSelect,
  isTitleFocused,
  navigation,
}: SchemaChangeDetailsProps) {
  const { data: change, error, isPending, refetch } = useGetSchemaChange({ schemaChangeId });

  if (isPending) {
    return (
      <SchemaChangeSummaryFrame
        navigation={navigation}
        header={
          <LoadingIndicator message="Loading the schema change..." className="justify-start" />
        }
      />
    );
  }

  if (error instanceof SchemaChangeNotFoundError) {
    return (
      <SchemaChangeSummaryFrame
        navigation={navigation}
        header={<span className="text-sm">This branch has no schema change with this ID.</span>}
        meta={
          <Button variant="outline" size="xs" className="self-start" onPress={onShowNewest}>
            View the newest schema change
          </Button>
        }
      />
    );
  }

  if (error) {
    return (
      <SchemaChangeSummaryFrame
        navigation={navigation}
        meta={
          <SchemaChangeLoadFailed
            message={`Could not load the schema change: ${error.message}`}
            onRetry={refetch}
          />
        }
      />
    );
  }

  const failedValidationPaths = getFailedValidationPaths(getStepValidations(change.steps.items));

  return (
    <div className="flex flex-col gap-6">
      <SchemaChangeSummary
        change={change}
        onSelect={onSelect}
        failedValidationPaths={failedValidationPaths}
        isTitleFocused={isTitleFocused}
        navigation={navigation}
      />
      <SchemaChangeOperations
        schemaChangeId={change.id}
        status={change.status}
        failedValidationPaths={failedValidationPaths}
      />
      <SchemaChangeSteps schemaChangeId={change.id} steps={change.steps} />
    </div>
  );
}
