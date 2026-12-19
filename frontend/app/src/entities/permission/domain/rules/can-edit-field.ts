import type {
  NodeAttributeWithMetadata,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { allowsEditInDefaultBranch } from "@/entities/permission/domain/rules/allows-edit-in-default-branch";
import { allowsEditInOtherBranches } from "@/entities/permission/domain/rules/allows-edit-in-other-branches";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

interface CanEditFieldParams {
  fieldSchema: AttributeSchema | RelationshipSchema;
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata | undefined;
  isDefaultBranch: boolean;
}

export function canEditField({
  fieldSchema,
  fieldData,
  isDefaultBranch,
}: CanEditFieldParams): boolean {
  if (fieldSchema.read_only) return false;

  const editPermission = fieldData?.permissions?.edit;
  if (!editPermission) return true;

  return isDefaultBranch
    ? allowsEditInDefaultBranch(editPermission)
    : allowsEditInOtherBranches(editPermission);
}
