import { Button } from "@infrahub/ui";
import { useForm } from "react-hook-form";
import { toast } from "react-toastify";

import EnumField from "@/shared/components/form/fields/enum.field";
import { RadioCardField } from "@/shared/components/form/fields/radio-card.field";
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
import {
  ACTION_ATTRIBUTE,
  OBJECT_PERMISSION_OBJECT,
} from "@/entities/permission/domain/model/permission";
import {
  APPLIES_TO_ATTRIBUTE,
  objectPermissionAppliesTo,
} from "@/entities/role-manager/domain/model/applies-to";
import { objectPermissionDecisions } from "@/entities/role-manager/domain/model/decision";
import { NamespaceKindFields } from "@/entities/role-manager/ui/namespace-kind-fields";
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
  const actionSchema = getAttributeSchema({ schema, attributeName: ACTION_ATTRIBUTE })!;
  const appliesToSchema = getAttributeSchema({ schema, attributeName: APPLIES_TO_ATTRIBUTE });
  const decisionSchema = getAttributeSchema({ schema, attributeName: "decision" })!;
  const rolesSchema = schema.relationships?.find(({ name }) => name === "roles")!;

  const defaultValues = {
    namespace: getAttributeDefaultValue({
      attributeSchema: namespaceSchema,
      objectData: currentObject,
    }),
    name: getAttributeDefaultValue({ attributeSchema: nameSchema, objectData: currentObject }),
    action: getAttributeDefaultValue({ attributeSchema: actionSchema, objectData: currentObject }),
    ...(appliesToSchema && {
      applies_to: getAttributeDefaultValue({
        attributeSchema: appliesToSchema,
        objectData: currentObject,
      }),
    }),
    decision: getAttributeDefaultValue({
      attributeSchema: decisionSchema,
      objectData: currentObject,
    }),
    roles: getRelationshipDefaultValue({ objectData: currentObject, relationshipName: "roles" }),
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
      <NamespaceKindFields
        namespaceDefaultValue={defaultValues.namespace}
        kindDefaultValue={defaultValues.name}
      />

      <EnumField
        name={ACTION_ATTRIBUTE}
        label="Action"
        defaultValue={defaultValues.action}
        items={actionSchema.enum ?? []}
        rules={{ required: true, validate: { required: isRequired } }}
      />

      {appliesToSchema && (
        <RadioCardField
          name={APPLIES_TO_ATTRIBUTE}
          label="Applies to"
          defaultValue={defaultValues.applies_to}
          description="Limit the permission to objects by their owners."
          items={objectPermissionAppliesTo}
          rules={{ required: true, validate: { required: isRequired } }}
        />
      )}

      <RadioCardField
        name="decision"
        label="Decision"
        defaultValue={defaultValues.decision}
        description={decisionSchema.description}
        items={objectPermissionDecisions}
        rules={{ required: true, validate: { required: isRequired } }}
      />

      <RelationshipManyField
        type="relationship"
        name="roles"
        label="Roles"
        relationship={rolesSchema}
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
