import { toast } from "react-toastify";

import type { FormFieldValue } from "@/shared/components/form/type";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormActions, FormSubmit } from "@/shared/components/ui/form";
import { usePrepareRedirect } from "@/shared/routing/navigation";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type {
  ConvertFieldMapping,
  ConvertFormFieldValue,
} from "@/entities/nodes/convert/domain/model/convert";
import { getFieldsMappingPayload } from "@/entities/nodes/convert/domain/rules/get-fields-mapping-payload";
import { ConvertFormField } from "@/entities/nodes/convert/ui/convert-form-field";
import { useConvertObjectMutation } from "@/entities/nodes/convert/ui/queries/convert-object.mutation";
import { useGetObjectConvertFieldsMapping } from "@/entities/nodes/convert/ui/queries/get-object-convert-fields-mapping.query";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

export default function ConvertFormWrapper({
  sourceObject,
  sourceSchema,
  targetSchema,
}: Omit<ConvertFormProps, "mappings">) {
  const {
    data: mappings,
    isPending,
    error,
  } = useGetObjectConvertFieldsMapping({
    sourceKind: sourceSchema.kind!,
    targetKind: targetSchema.kind!,
  });

  if (isPending) {
    return <LoadingIndicator className="p-4" />;
  }

  return (
    <ConvertForm
      mappings={error ? {} : mappings}
      sourceObject={sourceObject}
      sourceSchema={sourceSchema}
      targetSchema={targetSchema}
    />
  );
}

export interface ConvertFormProps {
  sourceObject: NodeObject;
  sourceSchema: ModelSchema;
  targetSchema: ModelSchema;
  mappings: Record<string, ConvertFieldMapping>;
}

function ConvertForm({ mappings, sourceObject, sourceSchema, targetSchema }: ConvertFormProps) {
  const objectUrls = useObjectUrls();

  const prepareRedirect = usePrepareRedirect();
  const { currentBranch } = useCurrentBranch();
  const { mutateAsync: convertObject } = useConvertObjectMutation();

  const fields = getFormFieldsFromSchema({
    schema: targetSchema,
    isDefaultBranch: !!currentBranch.is_default,
    parentSchema: null,
    parentData: null,
  });

  const handleSubmit = async (formData: {
    [key: string]: FormFieldValue | ConvertFormFieldValue;
  }) => {
    const fieldsMapping = getFieldsMappingPayload(fields, formData);

    const redirect = prepareRedirect();
    await convertObject(
      {
        nodeId: sourceObject.id,
        targetKind: targetSchema.kind!,
        fieldsMapping,
      },
      {
        onSuccess: async (result) => {
          toast(
            <Alert
              type={ALERT_TYPES.SUCCESS}
              message={`Successfully converted ${sourceSchema.label} to ${targetSchema.label}`}
            />
          );
          redirect(objectUrls.details(targetSchema.kind!, result.id));
        },
        onError: (error) => {
          console.error("Error during object conversion: ", error);
          toast(<Alert type={ALERT_TYPES.ERROR} message={error.message} />);
        },
      }
    );
  };

  return (
    <Form onSubmit={handleSubmit} className="divide-y divide-border-strong">
      {fields.map((field) => {
        return (
          <ConvertFormField
            key={field.name}
            field={field}
            sourceObject={sourceObject}
            sourceSchema={sourceSchema}
            conversionMapping={mappings[field.name]}
          />
        );
      })}

      <FormActions className="px-2">
        <FormSubmit>Convert</FormSubmit>
      </FormActions>
    </Form>
  );
}
