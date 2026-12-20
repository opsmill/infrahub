import { Button } from "@infrahub/ui";
import { useForm } from "react-hook-form";
import { toast } from "react-toastify";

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
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormActions, FormSubmit } from "@/shared/components/ui/form";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { ACCOUNT_GROUP_OBJECT, ACCOUNT_OBJECT } from "@/entities/role-manager/domain/model/account";
import { getAttributeSchema } from "@/entities/schema/domain/rules/get-attribute-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface AccountFormProps {
  currentObject?: NodeFieldsWithMetadata;
  onCancel?: () => void;
  onSuccess?: NodeFormProps["onSuccess"];
}

export const AccountForm = ({ currentObject, onSuccess, onCancel }: AccountFormProps) => {
  const { schema } = useSchema(ACCOUNT_OBJECT, { throwIfNotFound: true });
  const createObject = useCreateObjectMutation();
  const updateObject = useUpdateObjectMutation();

  const nameSchema = getAttributeSchema({ schema, attributeName: "name" })!;
  const passwordSchema = getAttributeSchema({ schema, attributeName: "password" })!;
  const descriptionSchema = getAttributeSchema({ schema, attributeName: "description" })!;

  const defaultValues = {
    name: getAttributeDefaultValue({ attributeSchema: nameSchema, objectData: currentObject }),
    password: getAttributeDefaultValue({
      attributeSchema: passwordSchema,
      objectData: currentObject,
    }),
    description: getAttributeDefaultValue({
      attributeSchema: descriptionSchema,
      objectData: currentObject,
    }),
    member_of_groups: getRelationshipDefaultValue({
      objectData: currentObject,
      relationshipName: "member_of_groups",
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
          objectKind: ACCOUNT_OBJECT,
          data: {
            id: currentObject.id,
            ...newObject,
          },
        },
        {
          onSuccess: async (updatedNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message={"Account updated!"} />, {
              toastId: "alert-success-account-updated",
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
          objectKind: ACCOUNT_OBJECT,
          data: newObject,
        },
        {
          onSuccess: async (newNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message="Account created!" />, {
              toastId: "alert-success-account-created",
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

      {!currentObject && (
        <InputField
          name="password"
          label="Password"
          defaultValue={defaultValues.password}
          type="password"
          rules={{
            required: true,
            validate: {
              required: isRequired,
            },
          }}
        />
      )}

      <InputField name="description" label="Description" defaultValue={defaultValues.description} />

      <RelationshipManyField
        name="member_of_groups"
        label="Groups"
        relationship={{
          name: "member_of_groups",
          peer: ACCOUNT_GROUP_OBJECT,
          cardinality: "many",
        }}
        schema={schema}
        defaultValue={defaultValues.member_of_groups}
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
