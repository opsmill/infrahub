import { BranchStatus } from "@/shared/api/graphql/generated/types";

import type {
  NodeAttributeWithMetadata,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import type { PermissionDecision } from "@/entities/permission/domain/model/permission";
import { allowsEditInDefaultBranch } from "@/entities/permission/domain/rules/allows-edit-in-default-branch";
import { allowsEditInOtherBranches } from "@/entities/permission/domain/rules/allows-edit-in-other-branches";
import { getMergeRestriction } from "@/entities/permission/domain/rules/get-merge-restriction";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

interface CanEditFieldParams {
  branchStatus?: BranchStatus;
  operation?: "value" | "metadata";
  fieldSchema: AttributeSchema | RelationshipSchema;
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata | undefined;
  isDefaultBranch: boolean;
}

export function getFieldEditDecision({
  fieldSchema,
  fieldData,
  isDefaultBranch,
  branchStatus,
  operation = "value",
}: CanEditFieldParams): PermissionDecision {
  if (fieldSchema.read_only) return { isAllowed: false, message: "This field is read-only." };
  const restriction = getMergeRestriction(branchStatus);
  if (restriction) return { isAllowed: false, message: restriction };
  if (branchStatus === BranchStatus.MERGED)
    return { isAllowed: false, message: "Cannot edit objects on a merged branch" };
  if (branchStatus === BranchStatus.NEED_REBASE)
    return { isAllowed: false, message: "Rebase this branch to edit the field." };
  const edit = fieldData?.permissions?.edit;
  if (!edit) {
    return operation === "metadata"
      ? { isAllowed: false, message: "Unable to determine permission to edit this field." }
      : { isAllowed: true };
  }
  const allowed = isDefaultBranch
    ? allowsEditInDefaultBranch(edit)
    : allowsEditInOtherBranches(edit);
  return allowed
    ? { isAllowed: true }
    : { isAllowed: false, message: "You don't have permission to edit this field." };
}

export function canEditField(params: CanEditFieldParams): boolean {
  return getFieldEditDecision(params).isAllowed;
}
