import type { UseQueryResult } from "@tanstack/react-query";

import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type { TargetLineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import { TargetFieldLineageMetadata } from "@/entities/nodes/object/ui/metadata/target-field-lineage-metadata";
import {
  TargetObjectLineageMetadata,
  type TargetObjectLineageMetadataState,
} from "@/entities/nodes/object/ui/metadata/target-object-lineage-metadata";
import { ObjectDetailsCard } from "@/entities/nodes/object/ui/object-details/object-details-card";
import { useGetTargetLineageMetadata } from "@/entities/nodes/object/ui/queries/get-target-lineage-metadata.query";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isFieldSetOnObjects } from "@/entities/schema/domain/rules/is-field-set-on-objects";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface TargetLineageMetadataCardProps {
  objectSchema: ModelSchema;
  objectData: NodeObjectWithMetadata;
}

/** The details of a profile or an object template, with the owners and the sources that it gives to its nodes. */
export function TargetLineageMetadataCard({
  objectSchema,
  objectData,
}: TargetLineageMetadataCardProps) {
  const targetLineageMetadataQuery = useGetTargetLineageMetadata({
    objectKind: objectData.__typename,
    objectId: objectData.id,
  });
  const { schema: targetSchema } = useSchema(objectSchema.name);
  const objectLineageMetadataState = getObjectLineageMetadataState(targetLineageMetadataQuery);
  const fieldLineageMetadata = targetLineageMetadataQuery.error
    ? undefined
    : targetLineageMetadataQuery.data?.fields;

  return (
    <ObjectDetailsCard
      objectSchema={objectSchema}
      objectData={objectData}
      summary={<TargetObjectLineageMetadata state={objectLineageMetadataState} />}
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
          <TargetFieldLineageMetadata
            fieldSchema={fieldSchema}
            lineage={fieldLineageMetadata?.[fieldSchema.name]}
          />
        );
      }}
    />
  );
}

// A failed refetch keeps the lineage of the last success, so the error is read before the data.
function getObjectLineageMetadataState({
  data,
  isPending,
  error,
}: UseQueryResult<TargetLineageMetadata>): TargetObjectLineageMetadataState {
  if (isPending) return { status: "pending" };

  if (error) return { status: "error", message: error.message };

  return { status: "loaded", lineage: data.object };
}
