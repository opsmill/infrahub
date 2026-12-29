import { toast } from "react-toastify";
import * as R from "remeda";

import { UNCHANGED_BULK_LINEAGE_METADATA } from "@/shared/components/form/constants";
import DynamicForm, {
  type DynamicFormLineageMetadata,
  type DynamicFormSubmitContext,
  type FormLineageMetadataConfig,
} from "@/shared/components/form/dynamic-form";
import type { MetadataDisabledReasonOf } from "@/shared/components/form/metadata-disabled-reason";
import { NodeFormHeader } from "@/shared/components/form/node-form-header";
import type { ProfileData } from "@/shared/components/form/object-form";
import type {
  DynamicFieldProps,
  FormBulkLineageMetadata,
  FormFieldValue,
  FormLineageMetadataSettings,
} from "@/shared/components/form/type";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";
import { getLineageMetadataDefaultValue } from "@/shared/components/form/utils/get-lineage-metadata-default-value";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import { getCreateObjectPayload } from "@/shared/components/form/utils/mutations/object-payload";
import { resetWithProfileDefaults } from "@/shared/components/form/utils/reset-with-profile-defaults";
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
  LineageMetadata,
  TargetLineageMetadata,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { BulkOwnersWarning } from "@/entities/nodes/object/ui/metadata/bulk-owners-warning";
import {
  INHERITED_LINEAGE_METADATA_CHOICES,
  NOTHING_TO_INHERIT_LINEAGE_METADATA_CHOICES,
  TARGET_LINEAGE_METADATA_CHOICES,
} from "@/entities/nodes/object/ui/metadata/lineage-metadata-choices";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import type {
  ObjectMetadataPermissions,
  PermissionDecision,
} from "@/entities/permission/domain/model/permission";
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
  metadataPermissions?: ObjectMetadataPermissions;
  profilesDecision?: PermissionDecision;
  profiles?: ProfileData[];
  currentObject?: NodeFieldsWithMetadata;
  currentObjectLineageMetadata?: LineageMetadata | null;
  currentTargetLineageMetadata?: TargetLineageMetadata | null;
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
  currentObjectLineageMetadata,
  currentTargetLineageMetadata,
  objectTemplate,
  schema,
  profiles,
  metadataPermissions,
  profilesDecision,
  onSuccess,
  isFilterForm,
  onSubmit,
  isUpdate,
  isBulkUpdate,
  ...props
}: NodeFormProps) => {
  const { currentBranch, mergeProtection } = useCurrentBranch();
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

  const hasLineageMetadata = !isFilterForm;
  const hasTargetLineageMetadata = hasLineageMetadata && isProfileOrTemplateSchema(schema);
  const objectSchema = hasTargetLineageMetadata ? getSchema(schema.name).schema : null;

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
    isBulkUpdate,
    withLineageMetadata: hasLineageMetadata,
    target: hasTargetLineageMetadata
      ? { schema: objectSchema, lineage: currentTargetLineageMetadata, metadataPermissions }
      : undefined,
    parentSchema,
    parentData,
  });

  const objectLineageMetadataSettings: FormLineageMetadataSettings | undefined = hasLineageMetadata
    ? {
        ...getObjectLineageMetadataSettings({ schema, lineage: currentObjectLineageMetadata }),
        metadataPermissions,
      }
    : undefined;
  const targetLineageMetadataSettings: FormLineageMetadataSettings | undefined =
    hasTargetLineageMetadata
      ? { ...getTargetLineageMetadataSettings({ schema, objectSchema }), metadataPermissions }
      : undefined;
  const [ownFields, targetFields] = R.partition(fields, (field) =>
    isProfileOrTemplateOwnAttribute({ schema, fieldName: field.name })
  );

  const metadata =
    objectLineageMetadataSettings &&
    formLineageMetadata({
      isBulkUpdate: !!isBulkUpdate,
      fields,
      objectLineageMetadata: currentObjectLineageMetadata,
      targetLineageMetadata: currentTargetLineageMetadata,
      hasTarget: !!targetLineageMetadataSettings,
    });

  async function onSubmitCreate(
    submittedValues: Record<string, FormFieldValue>,
    { initialValues, objectLineageMetadata, targetLineageMetadata }: DynamicFormSubmitContext
  ) {
    const newObject = getCreateObjectPayload({
      objectSchema: schema,
      initialValues,
      submittedValues,
      objectLineageMetadata,
      targetLineageMetadata,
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
      key={typeof currentObject?.id === "string" ? currentObject.id : schema.kind}
      resetWithDefaults={profiles !== undefined ? resetWithProfileDefaults : undefined}
      metadata={metadata}
      header={
        objectLineageMetadataSettings && {
          fields: ownFields,
          content: (
            <NodeFormHeader
              ownFields={ownFields}
              objectLineageMetadataSettings={objectLineageMetadataSettings}
              targetLineageMetadataSettings={targetLineageMetadataSettings}
              isBulkUpdate={!!isBulkUpdate}
            />
          ),
        }
      }
      fields={targetLineageMetadataSettings ? targetFields : fields}
      footer={
        objectLineageMetadataSettings &&
        isBulkUpdate && (
          <BulkOwnersWarning
            objectLineageMetadataSettings={objectLineageMetadataSettings}
            fields={fields}
          />
        )
      }
      onSubmit={(submittedValues, context) =>
        onSubmit
          ? onSubmit({
              submittedValues,
              ...context,
              profiles: profilesDecision?.isAllowed === false ? undefined : profiles,
            })
          : onSubmitCreate(submittedValues, context)
      }
      className={className}
      {...props}
    />
  );
};

interface GetObjectLineageMetadataSettingsParams {
  schema: NodeSchema | ProfileSchema;
  lineage: LineageMetadata | null | undefined;
}

function getObjectLineageMetadataSettings({
  schema,
  lineage,
}: GetObjectLineageMetadataSettingsParams): FormLineageMetadataSettings {
  const common = { ownership: lineage?.ownership ?? null };

  if (!isProfileOrTemplateSchema(schema)) {
    return {
      ...common,
      labelPrefix: schema.label ?? schema.name,
      lineageMetadataChoices: INHERITED_LINEAGE_METADATA_CHOICES,
    };
  }

  if (isProfileSchema(schema)) {
    return {
      ...common,
      labelPrefix: "Profile",
      lineageMetadataChoices: NOTHING_TO_INHERIT_LINEAGE_METADATA_CHOICES,
    };
  }

  return {
    ...common,
    labelPrefix: "Template",
    lineageMetadataChoices: NOTHING_TO_INHERIT_LINEAGE_METADATA_CHOICES,
  };
}

interface GetTargetLineageMetadataSettingsParams {
  schema: NodeSchema | ProfileSchema;
  objectSchema: ModelSchema | null;
}

function getTargetLineageMetadataSettings({
  schema,
  objectSchema,
}: GetTargetLineageMetadataSettingsParams): FormLineageMetadataSettings {
  return {
    labelPrefix: objectSchema?.label ?? schema.name,
    ownership: null,
    lineageMetadataChoices: TARGET_LINEAGE_METADATA_CHOICES,
  };
}

interface FormLineageMetadataParams {
  isBulkUpdate: boolean;
  fields: Array<DynamicFieldProps>;
  objectLineageMetadata: LineageMetadata | null | undefined;
  targetLineageMetadata: TargetLineageMetadata | null | undefined;
  hasTarget: boolean;
}

function formLineageMetadata({
  isBulkUpdate,
  fields,
  objectLineageMetadata,
  targetLineageMetadata,
  hasTarget,
}: FormLineageMetadataParams): FormLineageMetadataConfig {
  if (isBulkUpdate) {
    return { mode: "bulk", initialValues: initialBulkLineageMetadata({ fields, hasTarget }) };
  }

  return {
    mode: "single",
    initialValues: initialLineageMetadata({
      objectLineageMetadata,
      targetLineageMetadata,
      hasTarget,
    }),
  };
}

interface InitialLineageMetadataParams {
  objectLineageMetadata: LineageMetadata | null | undefined;
  targetLineageMetadata: TargetLineageMetadata | null | undefined;
  hasTarget: boolean;
}

function initialLineageMetadata({
  objectLineageMetadata,
  targetLineageMetadata,
  hasTarget,
}: InitialLineageMetadataParams): DynamicFormLineageMetadata {
  return {
    initialObjectLineageMetadata: getLineageMetadataDefaultValue(
      objectLineageMetadata ?? undefined
    ),
    initialTargetLineageMetadata: hasTarget
      ? getLineageMetadataDefaultValue(targetLineageMetadata?.object)
      : undefined,
  };
}

interface InitialBulkLineageMetadataParams {
  fields: Array<DynamicFieldProps>;
  hasTarget: boolean;
}

function initialBulkLineageMetadata({
  fields,
  hasTarget,
}: InitialBulkLineageMetadataParams): FormBulkLineageMetadata {
  return {
    object: UNCHANGED_BULK_LINEAGE_METADATA,
    ...(hasTarget && { target: UNCHANGED_BULK_LINEAGE_METADATA }),
    fields: Object.fromEntries(
      fields.flatMap(({ metadataField, lineageMetadataSettings }) =>
        metadataField && lineageMetadataSettings
          ? [
              [
                metadataField.name,
                R.mapValues(lineageMetadataSettings, () => UNCHANGED_BULK_LINEAGE_METADATA),
              ],
            ]
          : []
      )
    ),
  };
}
