import ObjectForm from "@/shared/components/form/object-form";
import { FormContext } from "@/shared/components/form/utils/form-context";

import { GROUP_GENERIC, GROUP_MEMBERS_RELATIONSHIP } from "@/entities/groups/domain/model/group";
import { AddGroupMembersForm } from "@/entities/groups/ui/add-group-members-form";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { SelectPeerForm } from "@/entities/nodes/object/ui/object-details/action-buttons/select-peer-form";
import { isRequiredParentOfPeer } from "@/entities/nodes/relationships/domain/rules/is-required-parent-of-peer";
import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface AddRelationshipFormProps {
  objectData: NodeObject;
  objectSchema: ModelSchema;
  relationshipSchema: RelationshipSchema;
  onSuccess: () => void;
  onCancel: () => void;
}

export function AddRelationshipForm(props: AddRelationshipFormProps) {
  return (
    <FormContext value={{ parentSchema: props.objectSchema, parentData: props.objectData }}>
      <AddRelationshipFormContent {...props} />
    </FormContext>
  );
}

function AddRelationshipFormContent({
  objectData,
  objectSchema,
  relationshipSchema,
  onSuccess,
  onCancel,
}: AddRelationshipFormProps) {
  const { schema: peerSchema } = useSchema(relationshipSchema.peer);

  if (isRequiredParentOfPeer({ objectSchema, relationshipSchema, peerSchema })) {
    return <ObjectForm kind={relationshipSchema.peer} onSuccess={onSuccess} onCancel={onCancel} />;
  }

  const addsGroupMembers =
    isOfKind(GROUP_GENERIC, objectSchema) && relationshipSchema.name === GROUP_MEMBERS_RELATIONSHIP;

  if (addsGroupMembers) {
    return (
      <AddGroupMembersForm
        groupId={objectData.id}
        membersRelationshipSchema={relationshipSchema}
        onSuccess={onSuccess}
        onCancel={onCancel}
      />
    );
  }

  return (
    <SelectPeerForm
      objectId={objectData.id}
      relationshipSchema={relationshipSchema}
      onSuccess={onSuccess}
      onCancel={onCancel}
    />
  );
}
