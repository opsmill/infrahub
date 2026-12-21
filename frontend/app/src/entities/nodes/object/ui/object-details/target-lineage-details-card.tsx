import type { UseQueryResult } from "@tanstack/react-query";

import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type { TargetLineage } from "@/entities/nodes/object/domain/model/node-metadata";
import { TargetFieldLineage } from "@/entities/nodes/object/ui/metadata/target-field-lineage";
import {
  TargetObjectLineage,
  type TargetObjectLineageState,
} from "@/entities/nodes/object/ui/metadata/target-object-lineage";
import { ObjectDetailsCard } from "@/entities/nodes/object/ui/object-details/object-details-card";
import { useGetTargetLineage } from "@/entities/nodes/object/ui/queries/get-target-lineage.query";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isFieldSetOnObjects } from "@/entities/schema/domain/rules/is-field-set-on-objects";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface TargetLineageDetailsCardProps {
  objectSchema: ModelSchema;
  objectData: NodeObjectWithMetadata;
}

/** The details of a profile or an object template, with the owners and the sources that it gives to its nodes. */
export function TargetLineageDetailsCard({
  objectSchema,
  objectData,
}: TargetLineageDetailsCardProps) {
  const targetLineageQuery = useGetTargetLineage({
    objectKind: objectData.__typename,
    objectId: objectData.id,
  });
  const { schema: targetSchema } = useSchema(objectSchema.name);
  const objectLineageState = getObjectLineageState(targetLineageQuery);
  const fieldLineages = targetLineageQuery.error ? undefined : targetLineageQuery.data?.fields;

  return (
    <ObjectDetailsCard
      objectSchema={objectSchema}
      objectData={objectData}
      summary={<TargetObjectLineage state={objectLineageState} />}
      renderFieldDetails={(fieldSchema) => {
        const isSetOnTargets =
          !!targetSchema &&
          isFieldSetOnObjects({
            schema: objectSchema,
            objectSchema: targetSchema,
            fieldName: fieldSchema.name,
          });
        if (!isSetOnTargets) return null;

        return (
          <TargetFieldLineage
            fieldSchema={fieldSchema}
            lineage={fieldLineages?.[fieldSchema.name]}
          />
        );
      }}
    />
  );
}

// A failed refetch keeps the lineage of the last success, so the error is read before the data.
function getObjectLineageState({
  data,
  isPending,
  error,
}: UseQueryResult<TargetLineage>): TargetObjectLineageState {
  if (isPending) return { status: "pending" };

  if (error) return { status: "error", message: error.message };

  return { status: "loaded", lineage: data.object };
}
