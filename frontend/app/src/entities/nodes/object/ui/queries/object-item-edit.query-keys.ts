import type { ContextParams } from "@/shared/api/types";

import type { ModelSchema } from "@/entities/schema/domain/model/schema";

interface ObjectItemEditDetailParams extends ContextParams {
  schema: Pick<ModelSchema, "hash">;
  templateTarget?: Pick<ModelSchema, "hash"> | null;
  objectKind: string;
  objectId: string;
  extraRelationshipNames?: string[];
}

export const objectItemEditQueryKeys = {
  all: ["object-item-edit"] as const,
  allWithContext: ({ branchName, atDate }: ContextParams) =>
    [...objectItemEditQueryKeys.all, branchName, atDate] as const,
  // The schemas decide which fields are fetched, so another version of a schema needs another key.
  detail: ({
    schema,
    templateTarget,
    objectKind,
    objectId,
    extraRelationshipNames,
    ...context
  }: ObjectItemEditDetailParams) =>
    [
      ...objectItemEditQueryKeys.allWithContext(context),
      objectKind,
      objectId,
      extraRelationshipNames,
      { schemaHash: schema.hash, templateTargetHash: templateTarget?.hash },
    ] as const,
};
