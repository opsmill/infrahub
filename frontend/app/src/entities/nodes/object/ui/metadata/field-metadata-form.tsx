import { Button } from "@infrahub/ui";
import React from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "react-toastify";

import { Row } from "@/shared/components/container";
import type { FormLineageMetadataValue } from "@/shared/components/form/type";
import { getLineageMetadataDefaultValue } from "@/shared/components/form/utils/get-lineage-metadata-default-value";
import { getUpdateObjectPayload } from "@/shared/components/form/utils/mutations/object-payload";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormSubmit } from "@/shared/components/ui/form";

import type {
  NodeAttributeWithMetadata,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { LineageMetadataInputs } from "@/entities/nodes/object/ui/metadata/lineage-metadata-inputs";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

const UNCHANGED_VALUE = { source: null, value: null };

interface FieldMetadataFormValues {
  metadata: FormLineageMetadataValue;
}

interface FieldMetadataFormProps {
  objectKind: string;
  objectId: string;
  fieldName: string;
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata;
  onCancel: () => void;
  onSuccess: () => void;
}

export function FieldMetadataForm({
  objectKind,
  objectId,
  fieldName,
  fieldData,
  onCancel,
  onSuccess,
}: FieldMetadataFormProps) {
  const { mutateAsync: updateObject } = useUpdateObjectMutation({
    onSuccess: () => {
      toast(<Alert type={ALERT_TYPES.SUCCESS} message="Metadata updated" />);
      onSuccess();
    },
  });

  const { schema } = useSchema(objectKind, { throwIfNotFound: true });
  const [initialValues] = React.useState(() => getLineageMetadataDefaultValue(fieldData));
  const form = useForm<FieldMetadataFormValues>({ defaultValues: { metadata: initialValues } });
  const metadata = useWatch({ control: form.control, name: "metadata" });
  const serverError = form.formState.errors.root?.server?.message;

  const onSubmit = async ({ metadata }: FieldMetadataFormValues) => {
    const payload = getUpdateObjectPayload({
      objectSchema: schema,
      initialValues: { [fieldName]: { ...UNCHANGED_VALUE, metadata: { own: initialValues } } },
      submittedValues: { [fieldName]: { ...UNCHANGED_VALUE, metadata: { own: metadata } } },
    });

    await updateObject({
      objectKind,
      data: { id: objectId, ...payload },
      processErrorMessage: (message) => form.setError("root.server", { type: "server", message }),
    });
  };

  return (
    <Form
      form={form}
      onSubmit={onSubmit}
      onCancel={onCancel}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.stopPropagation();
        onCancel();
      }}
      className="space-y-0"
    >
      <LineageMetadataInputs
        value={metadata}
        onChange={(nextMetadata) => form.setValue("metadata", nextMetadata, { shouldDirty: true })}
        autoFocus
      />

      {serverError && (
        <p role="alert" className="border-border-strong border-t p-2 text-danger text-xs">
          {serverError}
        </p>
      )}

      <Row className="justify-end gap-2 border-border-strong border-t p-2">
        <Button variant="outline" size="xs" onPress={onCancel}>
          Cancel
        </Button>
        <FormSubmit size="xs" isDisabled={!form.formState.isDirty}>
          Save
        </FormSubmit>
      </Row>
    </Form>
  );
}
