import { Button } from "@infrahub/ui";
import { useForm } from "react-hook-form";
import { toast } from "react-toastify";

import DropdownField from "@/shared/components/form/fields/dropdown.field";
import { RadioCardField } from "@/shared/components/form/fields/radio-card.field";
import RelationshipManyField from "@/shared/components/form/fields/relationships/relationship-many.field";
import { NameSelect } from "@/shared/components/form/name-select";
import type { NodeFormProps } from "@/shared/components/form/node-form";
import type { FormFieldValue } from "@/shared/components/form/type";
import { getAttributeDefaultValue } from "@/shared/components/form/utils/getAttributeDefaultValue";
import { getRelationshipDefaultValue } from "@/shared/components/form/utils/getRelationshipDefaultValue";
import { getCreateMutationFromFormDataOnly } from "@/shared/components/form/utils/mutations/getCreateMutationFromFormData";
import { isRequired } from "@/shared/components/form/utils/validation";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormActions, FormSubmit } from "@/shared/components/ui/form";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { OBJECT_PERMISSION_OBJECT } from "@/entities/permission/domain/model/permission";
import { ACCOUNT_ROLE_OBJECT } from "@/entities/role-manager/domain/model/account";
import { objectPermissionDecisions } from "@/entities/role-manager/domain/model/decision";
import { getAttributeSchema } from "@/entities/schema/domain/rules/get-attribute-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface ObjectPermissionFormProps {
  currentObject?: NodeFieldsWithMetadata;
  onCancel?: () => void;
  onSuccess?: NodeFormProps["onSuccess"];
}

export const ObjectPermissionForm = ({
  currentObject,
  onSuccess,
  onCancel,
}: ObjectPermissionFormProps) => {
  const { schema } = useSchema(OBJECT_PERMISSION_OBJECT, { throwIfNotFound: true });
  const createObject = useCreateObjectMutation();
  const updateObject = useUpdateObjectMutation();

  const namespaceSchema = getAttributeSchema({ schema, attributeName: "namespace" })!;
  const nameSchema = getAttributeSchema({ schema, attributeName: "name" })!;
  const actionSchema = getAttributeSchema({ schema, attributeName: "action" })!;
  const decisionSchema = getAttributeSchema({ schema, attributeName: "decision" })!;

  const defaultValues = {
    namespace: getAttributeDefaultValue({
      attributeSchema: namespaceSchema,
      objectData: currentObject,
    }),
    name: getAttributeDefaultValue({ attributeSchema: nameSchema, objectData: currentObject }),
    action: getAttributeDefaultValue({ attributeSchema: actionSchema, objectData: currentObject }),
    decision: getAttributeDefaultValue({
      attributeSchema: decisionSchema,
      objectData: currentObject,
    }),
    roles: getRelationshipDefaultValue({ objectData: currentObject, relationshipName: "roles" }),
  };

  const form = useForm({ defaultValues });

  const actionOptions = [
    {
      value: "any",
      label: "*",
    },
    {
      value: "view",
      label: "View",
    },
    {
      value: "create",
      label: "Create",
    },
    {
      value: "update",
      label: "Update",
    },
    {
      value: "delete",
      label: "Delete",
    },
  ];

  async function handleSubmit(data: Record<string, FormFieldValue>) {
    const newObject = getCreateMutationFromFormDataOnly(data, currentObject);

    if (!Object.keys(newObject).length) {
      return;
    }

    if (currentObject) {
      await updateObject.mutateAsync(
        {
          objectKind: OBJECT_PERMISSION_OBJECT,
          data: {
            id: currentObject.id,
            ...newObject,
          },
        },
        {
          onSuccess: async (updatedNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message={"Object permission updated!"} />, {
              toastId: "alert-success-object-permission-updated",
            });
            if (onSuccess) await onSuccess(updatedNode);
          },
          onError: (error) => {
            console.error("An error occurred while updating the object: ", error);
          },
        }
      );
    } else {
      await createObject.mutateAsync(
        {
          objectKind: OBJECT_PERMISSION_OBJECT,
          data: newObject,
        },
        {
          onSuccess: async (newNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message="Object permission created!" />, {
              toastId: "alert-success-object-permission-created",
            });
            if (onSuccess) await onSuccess(newNode);
          },
          onError: (error) => {
            console.error("An error occurred while creating the object: ", error);
          },
        }
      );
    }
  }

  return (
    <Form form={form} onSubmit={handleSubmit}>
      <NameSelect />

      <DropdownField
        name="action"
        label="Action"
        defaultValue={defaultValues.action}
        items={actionOptions}
        rules={{ required: true, validate: { required: isRequired } }}
      />

      <RadioCardField
        name="decision"
        label="Decision"
        defaultValue={defaultValues.decision}
        description={decisionSchema.description}
        items={objectPermissionDecisions}
        rules={{ required: true, validate: { required: isRequired } }}
      />

      <RelationshipManyField
        name="roles"
        label="Roles"
        relationship={{
          name: "roles",
          peer: ACCOUNT_ROLE_OBJECT,
          cardinality: "many",
        }}
        defaultValue={defaultValues.roles}
      />

      <FormActions>
        {onCancel && (
          <Button variant="outline" onPress={onCancel}>
            Cancel
          </Button>
        )}

        <FormSubmit>Save</FormSubmit>
      </FormActions>
    </Form>
  );
};
