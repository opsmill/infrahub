import { toast } from "react-toastify";

import DynamicForm from "@/shared/components/form/dynamic-form";
import type {
  DynamicRelationshipFieldProps,
  FormFieldPool,
  FormFieldValue,
  FormRelationshipValue,
} from "@/shared/components/form/type";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import type { NodeObject, NodeRelationshipOne } from "@/entities/nodes/object/domain/model/node";
import type { AddRelationshipsParams } from "@/entities/nodes/relationships/domain/use-cases/add-relationships";
import { useAddRelationships } from "@/entities/nodes/relationships/ui/queries/add-relationships.mutation";
import { getPoolKindFromSchema } from "@/entities/resource-manager/domain/rules/get-pool-kind-from-schema";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

type RelationshipId = AddRelationshipsParams["relationshipIds"][number];

const RELATION_FIELD_NAME = "relation";

interface SelectPeerFormProps {
  objectId: string;
  relationshipSchema: RelationshipSchema;
  onSuccess: () => void;
  onCancel: () => void;
}

export function SelectPeerForm({
  objectId,
  relationshipSchema,
  onSuccess,
  onCancel,
}: SelectPeerFormProps) {
  const { mutateAsync: addRelationship } = useAddRelationships();
  const peerSchema = useSchema(relationshipSchema.peer);
  const { parentData } = useCurrentFormContext();

  const poolKind = peerSchema.schema ? getPoolKindFromSchema(peerSchema.schema) : null;

  const pool: FormFieldPool | undefined =
    poolKind && peerSchema.schema?.kind
      ? { kind: poolKind, defaultAllocatedObjectKind: peerSchema.schema.kind }
      : undefined;

  const relationField: DynamicRelationshipFieldProps = {
    name: RELATION_FIELD_NAME,
    label: relationshipSchema.label ?? relationshipSchema.kind ?? "relationship",
    type: "relationship",
    relationship: { ...relationshipSchema, cardinality: "one", inherited: true },
    pool,
  };

  const addPeer = async (fieldValue: FormFieldValue | undefined) => {
    const relationshipId = toRelationshipId(fieldValue?.value);
    if (!relationshipId) return;

    await addRelationship({
      objectId,
      relationshipIds: [relationshipId],
      relationshipName: relationshipSchema.name,
    });

    toast(
      <Alert
        type={ALERT_TYPES.SUCCESS}
        message={`Association with ${relationshipSchema.peer} added`}
      />
    );

    onSuccess();
  };

  return (
    <DynamicForm
      defaultValues={getCommonParentValues(relationshipSchema, parentData)}
      fields={[relationField]}
      onSubmit={(formData) => addPeer(formData[RELATION_FIELD_NAME])}
      onCancel={onCancel}
    />
  );
}

// The panel has no sibling parent field, so the common_parent filter reads the viewed object's parent.
function getCommonParentValues(
  { common_parent: commonParent }: RelationshipSchema,
  objectData: NodeObject | null | undefined
): Record<string, FormRelationshipValue> | undefined {
  if (!commonParent) return undefined;

  const parent = (objectData?.[commonParent] as NodeRelationshipOne | undefined)?.node;
  if (!parent) return undefined;

  return { [commonParent]: { source: { type: "user" }, value: parent } };
}

function toRelationshipId(value: FormFieldValue["value"] | undefined): RelationshipId | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  if ("from_pool" in value) return { from_pool: { id: value.from_pool.id } };
  if ("id" in value && typeof value.id === "string") return value.id;
  return null;
}
