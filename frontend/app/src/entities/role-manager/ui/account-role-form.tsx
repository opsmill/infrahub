import { Button } from "@infrahub/ui";
import { useForm } from "react-hook-form";
import { toast } from "react-toastify";

import { LabelFormField } from "@/shared/components/form/fields/common";
import InputField from "@/shared/components/form/fields/input.field";
import RelationshipManyField from "@/shared/components/form/fields/relationships/relationship-many.field";
import type { NodeFormProps } from "@/shared/components/form/node-form";
import type { FormFieldValue } from "@/shared/components/form/type";
import { formFieldValueFactory } from "@/shared/components/form/utils/form-field-value-factory";
import { getAttributeDefaultValue } from "@/shared/components/form/utils/getAttributeDefaultValue";
import { getRelationshipDefaultValue } from "@/shared/components/form/utils/getRelationshipDefaultValue";
import {
  getCreateObjectPayload,
  getUpdateObjectPayload,
} from "@/shared/components/form/utils/mutations/object-payload";
import { isRequired } from "@/shared/components/form/utils/validation";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormActions, FormField, FormInput, FormSubmit } from "@/shared/components/ui/form";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import {
  ACCOUNT_GROUP_OBJECT,
  ACCOUNT_ROLE_OBJECT,
} from "@/entities/role-manager/domain/model/account";
import { PermissionCombobox } from "@/entities/role-manager/ui/permission-combobox";
import { getAttributeSchema } from "@/entities/schema/domain/rules/get-attribute-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface AccountRoleFormProps {
  currentObject?: NodeFieldsWithMetadata;
  onCancel?: () => void;
  onSuccess?: NodeFormProps["onSuccess"];
}

export const AccountRoleForm = ({ currentObject, onCancel, onSuccess }: AccountRoleFormProps) => {
  const { schema } = useSchema(ACCOUNT_ROLE_OBJECT, { throwIfNotFound: true });
  const createObject = useCreateObjectMutation();
  const updateObject = useUpdateObjectMutation();

  const nameSchema = getAttributeSchema({ schema, attributeName: "name" })!;

  const defaultValues = {
    name: getAttributeDefaultValue({ attributeSchema: nameSchema, objectData: currentObject }),
    groups: getRelationshipDefaultValue({
      objectData: currentObject,
      relationshipName: "groups",
    }),
    permissions: getRelationshipDefaultValue({
      objectData: currentObject,
      relationshipName: "permissions",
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
          objectKind: ACCOUNT_ROLE_OBJECT,
          data: {
            id: currentObject.id,
            ...newObject,
          },
        },
        {
          onSuccess: async (updatedNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message={"Role updated!"} />, {
              toastId: "alert-success-role-updated",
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
          objectKind: ACCOUNT_ROLE_OBJECT,
          data: newObject,
        },
        {
          onSuccess: async (newNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message="Role created!" />, {
              toastId: `alert-success-role-created-${newNode.id}`,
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

      <RelationshipManyField
        name="groups"
        label="Groups"
        relationship={{
          name: "groups",
          peer: ACCOUNT_GROUP_OBJECT,
          cardinality: "many",
        }}
        defaultValue={defaultValues.groups}
      />

      <FormField
        name="permissions"
        render={({ field }) => {
          const permissionsValue = formFieldValueFactory({
            currentValue: field.value,
            defaultValue: defaultValues.permissions,
          });
          const fieldData = field.value;
          return (
            <div className="flex flex-col gap-2">
              <LabelFormField label="Permissions" fieldData={fieldData} />

              <FormInput>
                <PermissionCombobox
                  {...field}
                  value={fieldData.value}
                  onChange={(newValue) => {
                    field.onChange(
                      permissionsValue.fromUser(newValue.length > 0 ? newValue : null)
                    );
                  }}
                />
              </FormInput>
            </div>
          );
        }}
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
