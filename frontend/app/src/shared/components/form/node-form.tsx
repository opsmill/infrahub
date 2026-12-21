import { toast } from "react-toastify";
import * as R from "remeda";

import { UNCHANGED_BULK_METADATA } from "@/shared/components/form/constants";
import DynamicForm, {
  type DynamicFormMetadata,
  type DynamicFormSubmitContext,
  type FormMetadataConfig,
} from "@/shared/components/form/dynamic-form";
import type { MetadataDisabledReasonOf } from "@/shared/components/form/metadata-disabled-reason";
import { NodeFormHeader } from "@/shared/components/form/node-form-header";
import type { ProfileData } from "@/shared/components/form/object-form";
import type {
  DynamicFieldProps,
  FormBulkMetadata,
  FormFieldValue,
  FormObjectMetadata,
} from "@/shared/components/form/type";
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
import type {
  DataLineage,
  TargetLineage,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { BulkOwnersWarning } from "@/entities/nodes/object/ui/metadata/bulk-owners-warning";
import {
  GIVEN_METADATA_CHOICES,
  INHERITED_METADATA_CHOICES,
  NOTHING_TO_INHERIT_METADATA_CHOICES,
  PROFILE_METADATA_CHOICES,
} from "@/entities/nodes/object/ui/metadata/metadata-choices";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useGetNumberPools } from "@/entities/resource-manager/ui/queries/get-number-pools.query";
import type { ModelSchema, NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";
import { isProfileOrTemplateOwnAttribute } from "@/entities/schema/domain/rules/is-profile-or-template-own-attribute";
import { isProfileOrTemplateSchema } from "@/entities/schema/domain/rules/is-profile-or-template-schema";
import { isProfileSchema } from "@/entities/schema/domain/rules/is-profile-schema";
import { isTemplateSchema } from "@/entities/schema/domain/rules/is-template-schema";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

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
  currentTargetLineage?: TargetLineage | null;
  objectTemplate?: NodeObject | null;
  isFilterForm?: boolean;
  isUpdate?: boolean;
  isBulkUpdate?: boolean;
  metadataDisabledReason?: MetadataDisabledReasonOf;
  onSubmit?: (data: NodeFormSubmitParams) => void;
  onSuccess?: (newObject: NodeCore) => void;
  onCancel?: () => void;
};

export const NodeForm = ({
  className,
  currentObject,
  currentObjectLineage,
  currentTargetLineage,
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

  const hasMetadata = !isFilterForm;
  const givesMetadata = hasMetadata && isProfileOrTemplateSchema(schema);
  const objectSchema = givesMetadata ? getSchema(schema.name).schema : null;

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
    target: givesMetadata ? { schema: objectSchema, lineage: currentTargetLineage } : undefined,
    parentSchema,
    parentData,
  });

  const objectMetadata: FormObjectMetadata | undefined = hasMetadata
    ? getObjectMetadata({ schema, lineage: currentObjectLineage })
    : undefined;
  const targetMetadata: FormObjectMetadata | undefined = givesMetadata
    ? getTargetMetadata({ schema, objectSchema })
    : undefined;
  const [ownFields, givenFields] = R.partition(fields, (field) =>
    isProfileOrTemplateOwnAttribute({ schema, fieldName: field.name })
  );

  const metadata =
    objectMetadata &&
    formMetadata({
      isBulkUpdate: !!isBulkUpdate,
      fields,
      objectLineage: currentObjectLineage,
      targetLineage: currentTargetLineage,
      hasTarget: !!targetMetadata,
    });

  async function onSubmitCreate(
    submittedValues: Record<string, FormFieldValue>,
    { initialValues, objectMetadata, targetMetadata }: DynamicFormSubmitContext
  ) {
    const newObject = getCreateObjectPayload({
      objectSchema: schema,
      initialValues,
      submittedValues,
      objectMetadata,
      targetMetadata,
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
      metadata={metadata}
      header={
        objectMetadata && {
          fields: ownFields,
          content: (
            <NodeFormHeader
              ownFields={ownFields}
              objectMetadata={objectMetadata}
              targetMetadata={targetMetadata}
              isBulkUpdate={!!isBulkUpdate}
            />
          ),
        }
      }
      fields={targetMetadata ? givenFields : fields}
      footer={
        objectMetadata &&
        isBulkUpdate && <BulkOwnersWarning objectMetadata={objectMetadata} fields={fields} />
      }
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

interface GetObjectMetadataParams {
  schema: NodeSchema | ProfileSchema;
  lineage: DataLineage | null | undefined;
}

function getObjectMetadata({ schema, lineage }: GetObjectMetadataParams): FormObjectMetadata {
  const common = { ownership: lineage?.ownership ?? null };

  if (!isProfileOrTemplateSchema(schema)) {
    return {
      ...common,
      label: `${schema.label ?? schema.name} metadata`,
      metadataChoices: INHERITED_METADATA_CHOICES,
    };
  }

  if (isProfileSchema(schema)) {
    return { ...common, label: "Profile metadata", metadataChoices: PROFILE_METADATA_CHOICES };
  }

  return {
    ...common,
    label: "Template metadata",
    metadataChoices: NOTHING_TO_INHERIT_METADATA_CHOICES,
  };
}

interface GetTargetMetadataParams {
  schema: NodeSchema | ProfileSchema;
  objectSchema: ModelSchema | null;
}

function getTargetMetadata({ schema, objectSchema }: GetTargetMetadataParams): FormObjectMetadata {
  return {
    label: `${objectSchema?.label ?? schema.name} metadata`,
    ownership: null,
    metadataChoices: GIVEN_METADATA_CHOICES,
  };
}

interface FormMetadataParams {
  isBulkUpdate: boolean;
  fields: Array<DynamicFieldProps>;
  objectLineage: DataLineage | null | undefined;
  targetLineage: TargetLineage | null | undefined;
  hasTarget: boolean;
}

function formMetadata({
  isBulkUpdate,
  fields,
  objectLineage,
  targetLineage,
  hasTarget,
}: FormMetadataParams): FormMetadataConfig {
  if (isBulkUpdate) {
    return { mode: "bulk", initialValues: unchangedBulkMetadata({ fields, hasTarget }) };
  }

  return {
    mode: "single",
    initialValues: startingMetadata({ objectLineage, targetLineage, hasTarget }),
  };
}

interface StartingMetadataParams {
  objectLineage: DataLineage | null | undefined;
  targetLineage: TargetLineage | null | undefined;
  hasTarget: boolean;
}

function startingMetadata({
  objectLineage,
  targetLineage,
  hasTarget,
}: StartingMetadataParams): DynamicFormMetadata {
  return {
    startingObjectMetadata: getMetadataDefaultValue(objectLineage ?? undefined),
    startingTargetMetadata: hasTarget ? getMetadataDefaultValue(targetLineage?.object) : undefined,
  };
}

interface UnchangedBulkMetadataParams {
  fields: Array<DynamicFieldProps>;
  hasTarget: boolean;
}

function unchangedBulkMetadata({
  fields,
  hasTarget,
}: UnchangedBulkMetadataParams): FormBulkMetadata {
  return {
    object: UNCHANGED_BULK_METADATA,
    ...(hasTarget && { target: UNCHANGED_BULK_METADATA }),
    fields: Object.fromEntries(
      fields.flatMap(({ metadataField, metadataSettings }) =>
        metadataField && metadataSettings
          ? [[metadataField.name, R.mapValues(metadataSettings, () => UNCHANGED_BULK_METADATA)]]
          : []
      )
    ),
  };
}
