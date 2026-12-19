import { Button } from "@infrahub/ui";
import { useForm } from "react-hook-form";
import { toast } from "react-toastify";

import DropdownField from "@/shared/components/form/fields/dropdown.field";
import InputField from "@/shared/components/form/fields/input.field";
import RelationshipManyField from "@/shared/components/form/fields/relationships/relationship-many.field";
import type { NodeFormProps } from "@/shared/components/form/node-form";
import type { FormFieldValue } from "@/shared/components/form/type";
import { getAttributeDefaultValue } from "@/shared/components/form/utils/getAttributeDefaultValue";
import { getRelationshipDefaultValue } from "@/shared/components/form/utils/getRelationshipDefaultValue";
import {
  getCreateObjectPayload,
  getUpdateObjectPayload,
} from "@/shared/components/form/utils/mutations/object-payload";
import { isRequired } from "@/shared/components/form/utils/validation";
import type { DropdownOption } from "@/shared/components/inputs/dropdown";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormActions, FormSubmit } from "@/shared/components/ui/form";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import {
  ACCOUNT_GROUP_OBJECT,
  ACCOUNT_OBJECT,
  ACCOUNT_ROLE_OBJECT,
} from "@/entities/role-manager/domain/model/account";
import { getAttributeSchema } from "@/entities/schema/domain/rules/get-attribute-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface AccountGroupFormProps {
  currentObject?: NodeFieldsWithMetadata;
  onCancel?: () => void;
  onSuccess?: NodeFormProps["onSuccess"];
}

export const AccountGroupForm = ({ currentObject, onSuccess, onCancel }: AccountGroupFormProps) => {
  const { schema } = useSchema(ACCOUNT_GROUP_OBJECT, { throwIfNotFound: true });
  const createObject = useCreateObjectMutation();
  const updateObject = useUpdateObjectMutation();

  const nameSchema = getAttributeSchema({ schema, attributeName: "name" })!;
  const descriptionSchema = getAttributeSchema({ schema, attributeName: "description" })!;
  const labelSchema = getAttributeSchema({ schema, attributeName: "label" })!;
  const groupTypeSchema = getAttributeSchema({ schema, attributeName: "group_type" })!;

  const defaultValues = {
    name: getAttributeDefaultValue({ attributeSchema: nameSchema, objectData: currentObject }),
    description: getAttributeDefaultValue({
      attributeSchema: descriptionSchema,
      objectData: currentObject,
    }),
    label: getAttributeDefaultValue({ attributeSchema: labelSchema, objectData: currentObject }),
    group_type: getAttributeDefaultValue({
      attributeSchema: groupTypeSchema,
      objectData: currentObject,
    }),
    roles: getRelationshipDefaultValue({ objectData: currentObject, relationshipName: "roles" }),
    members: getRelationshipDefaultValue({
      objectData: currentObject,
      relationshipName: "members",
    }),
  };

  const form = useForm({ defaultValues });

  async function handleSubmit(data: Record<string, FormFieldValue>) {
    const payloadParams = {
      objectSchema: schema,
      initialValues: defaultValues,
      submittedValues: data,
    };
    const newObject = currentObject
      ? getUpdateObjectPayload(payloadParams)
      : getCreateObjectPayload(payloadParams);

    if (!Object.keys(newObject).length) {
      return;
    }

    if (currentObject) {
      await updateObject.mutateAsync(
        {
          objectKind: ACCOUNT_GROUP_OBJECT,
          data: {
            id: currentObject.id,
            ...newObject,
          },
        },
        {
          onSuccess: async (updatedNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message={"Group updated!"} />, {
              toastId: "alert-success-group-updated",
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
          objectKind: ACCOUNT_GROUP_OBJECT,
          data: newObject,
        },
        {
          onSuccess: async (newNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message="Group created!" />, {
              toastId: "alert-success-group-created",
            });
            if (onSuccess) await onSuccess(newNode);
          },
          onError: (error) => {
            console.error("An error occurred while creating the object:", error);
          },
        }
      );
    }
  }

  const typeOptions: DropdownOption[] =
    groupTypeSchema.enum?.map((data) => ({ value: data as string, label: data as string })) ?? [];

  return (
    <Form form={form} onSubmit={handleSubmit}>
      <InputField
        name="name"
        label="Name"
        defaultValue={defaultValues.name}
        rules={{
          required: true,
          validate: {
            required: isRequired,
          },
        }}
      />

      <InputField name="description" label="Description" defaultValue={defaultValues.description} />

      <InputField name="label" label="Label" defaultValue={defaultValues.label} />

      <DropdownField
        name="group_type"
        label="Type"
        defaultValue={defaultValues.group_type}
        items={typeOptions}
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

      <RelationshipManyField
        name="members"
        label="Members"
        relationship={{
          name: "members",
          peer: ACCOUNT_OBJECT,
          cardinality: "many",
        }}
        defaultValue={defaultValues.members}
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
