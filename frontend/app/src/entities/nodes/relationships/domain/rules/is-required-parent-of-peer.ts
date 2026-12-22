import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";

interface IsRequiredParentOfPeerParams {
  objectSchema: ModelSchema;
  relationshipSchema: RelationshipSchema;
  peerSchema?: ModelSchema | null;
}

export function isRequiredParentOfPeer({
  objectSchema,
  relationshipSchema,
  peerSchema,
}: IsRequiredParentOfPeerParams): boolean {
  const peerRequiresObjectAsParent = !!peerSchema?.relationships?.some(
    (relationship) =>
      relationship.kind === "Parent" &&
      !relationship.optional &&
      isOfKind(relationship.peer, objectSchema)
  );

  return (
    relationshipSchema.kind === "Component" &&
    peerRequiresObjectAsParent &&
    !!relationshipSchema.peer
  );
}
