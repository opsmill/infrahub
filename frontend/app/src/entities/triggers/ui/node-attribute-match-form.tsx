import { Button } from "@infrahub/ui";
import { type FieldValues, useForm, useFormContext } from "react-hook-form";
import { toast } from "react-toastify";

import { DynamicField } from "@/shared/components/form/dynamic-form";
import { LabelFormField } from "@/shared/components/form/fields/common";
import DropdownField from "@/shared/components/form/fields/dropdown.field";
import type { NodeFormProps } from "@/shared/components/form/node-form";
import type {
  DynamicDropdownFieldProps,
  FormAttributeValue,
  FormFieldValue,
} from "@/shared/components/form/type";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import {
  getCreateObjectPayload,
  getUpdateObjectPayload,
} from "@/shared/components/form/utils/mutations/object-payload";
import type { DropdownOption } from "@/shared/components/inputs/dropdown";
import { Skeleton } from "@/shared/components/loading/skeleton";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormActions, FormSubmit } from "@/shared/components/ui/form";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import {
  NODE_TRIGGER_ATTRIBUTE_MATCH,
  NODE_TRIGGER_RULE,
} from "@/entities/triggers/domain/model/trigger";

interface NodeAttributeMatchFormProps extends NodeFormProps {}

export const NodeAttributeMatchForm = ({
  currentObject,
  objectTemplate,
  isUpdate,
  onSuccess,
  onCancel,
  ...props
}: NodeAttributeMatchFormProps) => {
  const { currentBranch } = useCurrentBranch();
  const { parentData, parentSchema } = useCurrentFormContext();
  const createObject = useCreateObjectMutation();
  const updateObject = useUpdateObjectMutation();

  const schemaFields = getFormFieldsFromSchema({
    ...props,
    initialObject: currentObject,
    objectTemplate,
    isDefaultBranch: !!currentBranch.is_default,
    isUpdate,
    parentData,
    parentSchema,
  });

  const attributeField = schemaFields.find((field) => {
    return field.name === "attribute_name";
  }) as DynamicDropdownFieldProps;

  const fields = schemaFields.filter((field) => {
    return field.name !== "attribute_name";
  });

  const defaultValues = Object.fromEntries(
    schemaFields.map((field) => [field.name, field.defaultValue])
  );

  const form = useForm<FieldValues>({
    defaultValues,
  });

  async function handleSubmit(data: Record<string, FormFieldValue>) {
    const payloadParams = {
      objectSchema: props.schema,
      initialValues: defaultValues,
      submittedValues: data,
    };
    const newObject = currentObject?.id
      ? getUpdateObjectPayload(payloadParams)
      : getCreateObjectPayload(payloadParams);

    if (!Object.keys(newObject).length) {
      return;
    }

    if (currentObject?.id) {
      await updateObject.mutateAsync(
        {
          objectKind: NODE_TRIGGER_ATTRIBUTE_MATCH,
          data: {
            id: currentObject.id,
            ...newObject,
          },
        },
        {
          onSuccess: async (updatedNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message={"Node attribute match updated!"} />, {
              toastId: "alert-success-node-attribute-match-updated",
            });
            if (onSuccess) await onSuccess(updatedNode);
          },
          onError: (error) => {
            console.error("An error occurred while creating the object: ", error);
          },
        }
      );
    } else {
      await createObject.mutateAsync(
        {
          objectKind: NODE_TRIGGER_ATTRIBUTE_MATCH,
          data: newObject,
        },
        {
          onSuccess: (newNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message="Node attribute match created!" />, {
              toastId: "alert-success-node-attribute-match-created",
            });
            if (onSuccess) onSuccess(newNode);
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
      <NodeAttributeField field={attributeField} />

      {fields.map((field) => {
        return <DynamicField key={field.name} {...field} />;
      })}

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

interface NodeAttributeFieldProps {
  field?: DynamicDropdownFieldProps;
}

const NodeAttributeField = ({ field }: NodeAttributeFieldProps) => {
  const form = useFormContext();

  const { schema } = useSchema(NODE_TRIGGER_RULE, { throwIfNotFound: true });
  const selectedTriggerField: FormAttributeValue = form.watch("trigger");

  const { data, isPending } = useGetObject({
    objectId: selectedTriggerField.value?.id,
    objectSchema: schema,
  });

  const { schema: peerSchema } = useSchema(data?.node_kind?.value);

  if (isPending) {
    return (
      <div className="space-y-2">
        <LabelFormField
          label={"Attribute Name"}
          required={!!field?.rules?.required}
          description={field?.description}
        />

        <Skeleton className="h-10 w-full" />
      </div>
    );
  }

  const attributeOptions: Array<DropdownOption> =
    peerSchema?.attributes?.map((attribute) => {
      return {
        value: attribute.name,
        label: attribute.label ?? attribute.name,
      };
    }) ?? [];

  return (
    <DropdownField
      {...field}
      key={data?.node_kind?.value}
      name="attribute_name"
      items={attributeOptions}
    />
  );
};
