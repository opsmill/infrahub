import { toast } from "react-toastify";

import DynamicForm, { type DynamicFormProps } from "@/shared/components/form/dynamic-form";
import type { ProfileData } from "@/shared/components/form/object-form";
import type { DynamicFieldProps, FormFieldValue } from "@/shared/components/form/type";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import { getCreateMutationFromFormData } from "@/shared/components/form/utils/mutations/getCreateMutationFromFormData";
import { shouldAllowEmptySubmission } from "@/shared/components/form/utils/shouldAllowEmptySubmission";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type {
  NodeCore,
  NodeFieldsWithMetadata,
  NodeObject,
} from "@/entities/nodes/object/domain/model/node";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useGetNumberPools } from "@/entities/resource-manager/ui/queries/get-number-pools.query";
import type { NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";
import { isTemplateSchema } from "@/entities/schema/domain/rules/is-template-schema";

export type NodeFormSubmitParams = {
  fields: Array<DynamicFieldProps>;
  formData: Record<string, FormFieldValue>;
  profiles?: Array<ProfileData>;
};

export type NodeFormProps = {
  className?: string;
  schema: NodeSchema | ProfileSchema;
  profiles?: ProfileData[];
  currentObject?: NodeFieldsWithMetadata;
  objectTemplate?: NodeObject | null;
  isFilterForm?: boolean;
  isUpdate?: boolean;
  isBulkUpdate?: boolean;
  onSubmit?: (data: NodeFormSubmitParams) => void;
  onSuccess?: (newObject: NodeCore) => void;
  onCancel?: () => void;
  leadingContentBySection?: DynamicFormProps["leadingContentBySection"];
};

export const NodeForm = ({
  className,
  currentObject,
  objectTemplate,
  schema,
  profiles,
  onSuccess,
  isFilterForm,
  onSubmit,
  isUpdate,
  isBulkUpdate,
  leadingContentBySection,
  ...props
}: NodeFormProps) => {
  const auth = useAuth();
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

  const fields = getFormFieldsFromSchema({
    schema,
    profiles,
    initialObject: currentObject,
    objectTemplate,
    auth,
    isDefaultBranch: !!currentBranch.is_default,
    isFilterForm,
    pools: numberPools,
    isUpdate,
    isBulkUpdate,
    parentSchema,
    parentData,
  });

  async function onSubmitCreate(data: Record<string, FormFieldValue>) {
    const newObject = getCreateMutationFromFormData(fields, data, objectTemplate?.id);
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
      fields={fields}
      sections={schema.sections}
      leadingContentBySection={leadingContentBySection}
      onSubmit={(formData: Record<string, FormFieldValue>) =>
        onSubmit ? onSubmit({ formData, fields, profiles }) : onSubmitCreate(formData)
      }
      className={className}
      {...props}
    />
  );
};
