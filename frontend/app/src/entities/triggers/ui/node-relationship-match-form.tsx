import { Button } from "@infrahub/ui";
import { useEffect, useState } from "react";
import { type FieldValues, useForm, useFormContext } from "react-hook-form";
import { toast } from "react-toastify";

import { DynamicField } from "@/shared/components/form/dynamic-form";
import { LabelFormField } from "@/shared/components/form/fields/common";
import DropdownField from "@/shared/components/form/fields/dropdown.field";
import PeerField from "@/shared/components/form/fields/peer.field";
import type { NodeFormProps } from "@/shared/components/form/node-form";
import type {
  DynamicDropdownFieldProps,
  DynamicFieldProps,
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
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import {
  NODE_TRIGGER_RELATIONSHIP_MATCH,
  NODE_TRIGGER_RULE,
} from "@/entities/triggers/domain/model/trigger";

interface NodeRelationshipMatchFormProps extends NodeFormProps {}

export const NodeRelationshipMatchForm = ({
  currentObject,
  objectTemplate,
  isUpdate,
  onSuccess,
  onCancel,
  ...props
}: NodeRelationshipMatchFormProps) => {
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

  const fields = schemaFields.filter((field) => {
    return field.name !== "relationship_name" && field.name !== "peer";
  });

  const fieldDefaultValues = Object.fromEntries(
    schemaFields.map((field) => [field.name, field.defaultValue])
  );

  const defaultValues = {
    ...fieldDefaultValues,
    peer: {
      source: fieldDefaultValues.peer?.source,
      value: { id: fieldDefaultValues.peer?.value },
    },
  };

  const form = useForm<FieldValues>({
    defaultValues,
  });

  async function handleSubmit(data: Record<string, FormFieldValue>) {
    // `peer` is a text attribute that holds the ID of the node picked in the form.
    const fieldsWithoutPeer = schemaFields.filter((field) => field.name !== "peer");
    const peerId = (data.peer?.value as NodeCore | null | undefined)?.id;
    const newObject = {
      ...(currentObject?.id
        ? getUpdateObjectPayload({ fields: fieldsWithoutPeer, formData: data })
        : getCreateObjectPayload({ fields: fieldsWithoutPeer, formData: data })),
      ...(peerId && { peer: { value: peerId } }),
    };

    if (!Object.keys(newObject).length) {
      return;
    }

    if (currentObject?.id) {
      await updateObject.mutateAsync(
        {
          objectKind: NODE_TRIGGER_RELATIONSHIP_MATCH,
          data: {
            id: currentObject.id,
            ...newObject,
          },
        },
        {
          onSuccess: async (updatedNode) => {
            toast(
              <Alert type={ALERT_TYPES.SUCCESS} message={"Node relationship match updated!"} />,
              {
                toastId: "alert-success-node-relationship-match-updated",
              }
            );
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
          objectKind: NODE_TRIGGER_RELATIONSHIP_MATCH,
          data: {
            ...newObject,
          },
        },
        {
          onSuccess: async (newNode) => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message="Node relationship match created!" />, {
              toastId: "alert-success-node-relationship-match-created",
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
      <NodeRelationshipField schemaFields={schemaFields} />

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

interface NodeRelationshipFieldProps {
  schemaFields: Array<DynamicFieldProps>;
}

const NodeRelationshipField = ({ schemaFields }: NodeRelationshipFieldProps) => {
  const form = useFormContext();

  const { schema } = useSchema(NODE_TRIGGER_RULE, { throwIfNotFound: true });
  const selectedTriggerField: FormAttributeValue = form.watch("trigger");
  const selectedRelationshipField: FormAttributeValue = form.watch("relationship_name");

  const { data, isPending } = useGetObject({
    objectId: selectedTriggerField.value?.id,
    objectSchema: schema,
  });

  const [peerKind, setPeerKind] = useState<string | null>(null);

  const relationshipField = schemaFields.find((field) => {
    return field.name === "relationship_name";
  }) as DynamicDropdownFieldProps;

  const peerField = schemaFields.find((field) => {
    return field.name === "peer";
  });

  const { schema: peerSchema } = useSchema(data?.node_kind?.value);

  const relationshipOptions: Array<DropdownOption> =
    peerSchema?.relationships?.map((relationship) => {
      return {
        value: relationship.name,
        label: relationship.label ?? relationship.name,
      };
    }) ?? [];

  useEffect(() => {
    if (!selectedRelationshipField?.value) {
      return setPeerKind(null);
    }

    const relationshipSchema = peerSchema?.relationships?.find((relationship) => {
      return relationship.name === selectedRelationshipField?.value;
    });

    setPeerKind(relationshipSchema?.peer ?? null);
  }, [selectedRelationshipField?.value, data?.node_kind?.value]);

  if (isPending) {
    return (
      <div className="space-y-4">
        <div className="space-y-2">
          <LabelFormField
            label={relationshipField.label}
            required={!!relationshipField?.rules?.required}
            description={relationshipField?.description}
          />

          <Skeleton className="h-10 w-full" />
        </div>
        <div className="space-y-2">
          <LabelFormField
            label={peerField.label}
            required={!!peerField?.rules?.required}
            description={peerField?.description}
          />

          <Skeleton className="h-10 w-full" />
        </div>
      </div>
    );
  }

  return (
    <>
      <DropdownField
        {...relationshipField}
        key={data?.node_kind?.value}
        items={relationshipOptions}
      />

      <PeerField
        {...peerField}
        key={`${data?.node_kind?.value}_${selectedRelationshipField?.value}`}
        peer={peerKind}
        disabled={!peerKind}
      />
    </>
  );
};
