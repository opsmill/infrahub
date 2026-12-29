import { Button } from "@infrahub/ui";
import { useState } from "react";
import { toast } from "react-toastify";

import { queryClient } from "@/shared/api/rest/client";
import { DynamicField } from "@/shared/components/form/dynamic-form";
import { FileField } from "@/shared/components/form/fields/file.field";
import type { ProfileData } from "@/shared/components/form/object-form";
import type { FormFieldValue } from "@/shared/components/form/type";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import {
  getCreateObjectPayload,
  getUpdateObjectPayload,
} from "@/shared/components/form/utils/mutations/object-payload";
import { isRequired } from "@/shared/components/form/utils/validation";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormActions, FormSubmit, type FormSubmitContext } from "@/shared/components/ui/form";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type {
  NodeCore,
  NodeFieldsWithMetadata,
  NodeObject,
} from "@/entities/nodes/object/domain/model/node";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import type { PermissionDecision } from "@/entities/permission/domain/model/permission";
import { useGetNumberPools } from "@/entities/resource-manager/ui/queries/get-number-pools.query";
import type { NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";

export type CoreFileFormData = Record<string, FormFieldValue>;

export type CoreFileFormProps = {
  className?: string;
  schema: NodeSchema | ProfileSchema;
  profilesDecision?: PermissionDecision;
  profiles?: ProfileData[];
  currentObject?: NodeFieldsWithMetadata;
  objectTemplate?: NodeObject | null;
  isFilterForm?: boolean;
  isUpdate?: boolean;
  onSuccess?: (newObject: NodeCore) => void;
  onCancel?: () => void;
};

function getExistingFileInfo(currentObject?: NodeFieldsWithMetadata) {
  if (!currentObject) return null;

  const fileName =
    (currentObject.file_name as { value?: string })?.value ||
    (currentObject.name as { value?: string })?.value;

  if (!fileName) return null;

  return {
    fileName,
    fileSize: (currentObject.file_size as { value?: number })?.value,
    contentType: (currentObject.file_type as { value?: string })?.value,
  };
}

export function CoreFileForm({
  className,
  currentObject,
  objectTemplate,
  schema,
  profiles,
  profilesDecision,
  onSuccess,
  onCancel,
  isFilterForm,
  isUpdate = false,
}: CoreFileFormProps) {
  const { currentBranch, mergeProtection } = useCurrentBranch();
  const { parentData, parentSchema } = useCurrentFormContext();
  const createObject = useCreateObjectMutation();
  const updateObject = useUpdateObjectMutation();
  const [selectedFile, setSelectedFile] = useState<File | null>(null);

  const existingFile = getExistingFileInfo(currentObject);

  const { data: numberPools, isPending } = useGetNumberPools({
    objectKinds: [schema.kind as string, ...(schema.inherit_from ?? [])],
  });

  if (isPending) return <LoadingIndicator className="my-4" />;

  const fields = getFormFieldsFromSchema({
    schema,
    profiles,
    currentObject,
    objectTemplate,
    isDefaultBranch: !!currentBranch.is_default,
    branchStatus: mergeProtection ?? currentBranch.status,
    isFilterForm,
    pools: numberPools,
    isUpdate,
    parentSchema,
    parentData,
  });

  const formDefaultValues = Object.fromEntries(
    fields.map((field) => [field.name, field.defaultValue])
  );

  async function onSubmit(submittedValues: CoreFileFormData, { initialValues }: FormSubmitContext) {
    if (!isUpdate && !selectedFile) return;

    const mutationParams = {
      objectKind: schema.kind as string,
      profileIds:
        profilesDecision?.isAllowed === false ? undefined : profiles?.map((profile) => profile.id),
      ...(selectedFile && { file: selectedFile }),
    };

    try {
      if (isUpdate) {
        const updatedData: Record<string, unknown> = getUpdateObjectPayload({
          objectSchema: schema,
          initialValues,
          submittedValues,
        });

        const hasDataChanges = Object.keys(updatedData).length > 0;
        const hasFileChange = selectedFile !== null;

        if (!hasDataChanges && !hasFileChange) {
          // No changes detected, skip submission
          return;
        }

        if (currentObject?.id) updatedData.id = currentObject.id;

        await updateObject.mutateAsync(
          { ...mutationParams, data: updatedData },
          {
            onSuccess: async (updatedNode) => {
              // Invalidate file queries to refresh the UI
              await queryClient.invalidateQueries({ queryKey: objectQueryKeys.all });

              toast(<Alert type={ALERT_TYPES.SUCCESS} message={`${schema?.name} updated`} />, {
                // Per-node id: a constant per-kind id makes react-toastify dedupe rapid
                // successive operations on different objects of the same kind.
                toastId: `alert-success-${schema?.name}-updated-${updatedNode.id}`,
              });
              if (onSuccess) await onSuccess(updatedNode);
            },
          }
        );
      } else {
        const newObject = getCreateObjectPayload({
          objectSchema: schema,
          initialValues,
          submittedValues,
          objectTemplateId: objectTemplate?.id,
        });

        await createObject.mutateAsync(
          { ...mutationParams, data: newObject },
          {
            onSuccess: async (newNode) => {
              toast(<Alert type={ALERT_TYPES.SUCCESS} message={`${schema?.name} created`} />, {
                toastId: `alert-success-${schema?.name}-created-${newNode.id}`,
              });
              if (onSuccess) await onSuccess(newNode);
            },
          }
        );
      }
    } catch (error) {
      toast(
        <Alert
          type={ALERT_TYPES.ERROR}
          message={`Failed to ${isUpdate ? "update" : "upload"} file`}
        />,
        { toastId: "alert-error-file-operation" }
      );
      throw error;
    }
  }

  return (
    <Form<CoreFileFormData>
      onSubmit={onSubmit}
      defaultValues={formDefaultValues}
      className={className}
    >
      <FileField
        name="file"
        label="File"
        rules={!isUpdate ? { required: true, validate: { required: isRequired } } : undefined}
        selectedFile={selectedFile}
        existingFile={existingFile}
        onFileSelect={setSelectedFile}
      />

      {fields.map((field) => (
        <DynamicField key={`${field.type}_${field.name}`} {...field} />
      ))}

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
}
