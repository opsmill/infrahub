import { toast } from "react-toastify";

import DynamicForm, { type DynamicFormSubmitContext } from "@/shared/components/form/dynamic-form";
import type { ProfileData } from "@/shared/components/form/object-form";
import type { FormFieldValue, FormObjectMetadata } from "@/shared/components/form/type";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import { getMetadataDefaultValue } from "@/shared/components/form/utils/getMetadataDefaultValue";
import { getCreateObjectPayload } from "@/shared/components/form/utils/mutations/object-payload";
import { shouldAllowEmptySubmission } from "@/shared/components/form/utils/shouldAllowEmptySubmission";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type {
  NodeCore,
  NodeFieldsWithMetadata,
  NodeObject,
} from "@/entities/nodes/object/domain/model/node";
import type { DataLineage } from "@/entities/nodes/object/domain/model/node-metadata";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useGetNumberPools } from "@/entities/resource-manager/ui/queries/get-number-pools.query";
import type { NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";
import { isProfileSchema } from "@/entities/schema/domain/rules/is-profile-schema";
import { isTemplateSchema } from "@/entities/schema/domain/rules/is-template-schema";

export interface NodeFormSubmitParams extends DynamicFormSubmitContext {
  submittedValues: Record<string, FormFieldValue>;
  profiles?: Array<ProfileData>;
}

export type NodeFormProps = {
  className?: string;
  schema: NodeSchema | ProfileSchema;
  profiles?: ProfileData[];
  currentObject?: NodeFieldsWithMetadata;
  currentObjectLineage?: DataLineage | null;
  objectTemplate?: NodeObject | null;
  isFilterForm?: boolean;
  isUpdate?: boolean;
  isBulkUpdate?: boolean;
  metadataDisabledReason?: (values: Record<string, FormFieldValue>) => string | undefined;
  onSubmit?: (data: NodeFormSubmitParams) => void;
  onSuccess?: (newObject: NodeCore) => void;
  onCancel?: () => void;
};

export const NodeForm = ({
  className,
  currentObject,
  currentObjectLineage,
  objectTemplate,
  schema,
  profiles,
  onSuccess,
  isFilterForm,
  onSubmit,
  isUpdate,
  isBulkUpdate,
  ...props
}: NodeFormProps) => {
  const { currentBranch } = useCurrentBranch();
  const { parentData, parentSchema } = useCurrentFormContext();
  const createObject = useCreateObjectMutation();

  const { data: numberPools, isPending } = useGetNumberPools({
    objectKinds: [
      schema.kind!,
      ...(schema.inherit_from ?? []),
      ...(isTemplateSchema(schema) ? [schema.name] : []),
    ],
  });

  if (isPending) return <LoadingIndicator className="my-4" />;

  const objectMetadataLabel = `${schema.label ?? schema.name} metadata`;
  const hasMetadata =
    !isFilterForm && !isBulkUpdate && !isProfileSchema(schema) && !isTemplateSchema(schema);

  const fields = getFormFieldsFromSchema({
    schema,
    profiles,
    initialObject: currentObject,
    objectTemplate,
    isDefaultBranch: !!currentBranch.is_default,
    isFilterForm,
    pools: numberPools,
    isUpdate,
    isBulkUpdate,
    withMetadata: hasMetadata,
    parentSchema,
    parentData,
  });

  const objectMetadata: FormObjectMetadata | undefined = hasMetadata
    ? {
        label: objectMetadataLabel,
        ownership: currentObjectLineage?.ownership ?? null,
        startingValue: getMetadataDefaultValue(currentObjectLineage ?? undefined),
      }
    : undefined;

  async function onSubmitCreate(
    submittedValues: Record<string, FormFieldValue>,
    { initialValues, submittedObjectMetadata }: DynamicFormSubmitContext
  ) {
    const newObject = getCreateObjectPayload({
      objectSchema: schema,
      initialValues,
      submittedValues,
      submittedObjectMetadata,
      objectTemplateId: objectTemplate?.id,
    });
    const isObjectEmpty = Object.keys(newObject).length === 0;
    const isProfilesEmpty = !profiles || profiles.length === 0;

    if (isObjectEmpty && isProfilesEmpty && !shouldAllowEmptySubmission(schema)) {
      return;
    }

    await createObject.mutateAsync(
      {
        objectKind: schema.kind as string,
        data: newObject,
        profileIds: profiles?.map((profile) => profile.id),
      },
      {
        onSuccess: async (newObject) => {
          toast(<Alert type={ALERT_TYPES.SUCCESS} message={`${schema?.name} created`} />, {
            // Per-node id so creating several objects of the same kind in quick succession
            // each render their own toast (react-toastify treats a re-used active toastId as
            // a no-op for the autoClose window).
            toastId: `alert-success-${schema?.name}-created-${newObject.id}`,
          });

          if (onSuccess) await onSuccess(newObject);
        },
        onError: (error) => {
          console.error("An error occurred while creating the object: ", error);
        },
      }
    );
  }

  return (
    <DynamicForm
      isBulkUpdate={isBulkUpdate}
      hasMetadata={hasMetadata}
      objectMetadata={objectMetadata}
      fields={fields}
      onSubmit={(submittedValues, context) =>
        onSubmit
          ? onSubmit({ submittedValues, ...context, profiles })
          : onSubmitCreate(submittedValues, context)
      }
      className={className}
      {...props}
    />
  );
};
