import type { BranchStatus } from "@/shared/api/graphql/generated/types";
import type { ProfileData } from "@/shared/components/form/object-form";
import type {
  DynamicRelationshipFieldProps,
  FormRelationshipValue,
  RelationshipFieldType,
} from "@/shared/components/form/type";
import { getRelationshipDefaultValue } from "@/shared/components/form/utils/getRelationshipDefaultValue";
import { getRelationshipParent } from "@/shared/components/form/utils/getRelationshipParent";
import { isRequired } from "@/shared/components/form/utils/validation";

import type {
  NodeFieldsWithMetadata,
  NodeObject,
  NodeRelationship,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { getTemplatePoolRelationshipName } from "@/entities/nodes/object/domain/rules/get-template-pool-relationship-name";
import { canEditField } from "@/entities/permission/domain/rules/can-edit-field";
import { getPoolKindFromSchema } from "@/entities/resource-manager/domain/rules/get-pool-kind-from-schema";
import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { validateRelationshipMany } from "@/entities/schema/domain/rules/validation/validate-relationship-many";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

interface GetFieldLabelParams {
  type?: RelationshipFieldType;
  relationshipSchema: RelationshipSchema;
  peerSchema?: ModelSchema | null;
}

const getFormFieldLabel = ({ type, relationshipSchema, peerSchema }: GetFieldLabelParams) => {
  const label = getRelationshipLabel(relationshipSchema, peerSchema);

  if (type === "relationship-add") {
    return `Add ${label}`;
  }

  if (type === "relationship-remove") {
    return `Remove ${label}`;
  }

  return label;
};

interface GetFormFieldFromRelationshipParams {
  type?: RelationshipFieldType;
  name?: string;
  isDefaultBranch: boolean;
  branchStatus?: BranchStatus;
  isFilterForm: boolean;
  isBulkUpdate?: boolean;
  relationshipSchema: RelationshipSchema;
  objectData?: NodeFieldsWithMetadata;
  objectTemplate?: NodeObject | null;
  profiles?: Array<ProfileData>;
  schema: ModelSchema;
  parentSchema?: ModelSchema | null;
  parentData?: NodeObject | null;
}

export const getFormFieldFromRelationship = ({
  type,
  name,
  relationshipSchema,
  objectData,
  objectTemplate,
  profiles,
  isFilterForm = false,
  isBulkUpdate,
  schema,
  parentSchema,
  parentData,
  isDefaultBranch,
  branchStatus,
}: GetFormFieldFromRelationshipParams): DynamicRelationshipFieldProps => {
  const { schema: peerSchema } = getSchema(relationshipSchema.peer);

  const label = getFormFieldLabel({ type, relationshipSchema, peerSchema });

  const relationshipData = objectData?.[relationshipSchema.name] as NodeRelationship | undefined;

  const relationshipTemplate = objectTemplate?.[relationshipSchema.name] as
    | NodeRelationship
    | undefined;

  const poolKind = peerSchema ? getPoolKindFromSchema(peerSchema) : null;

  const fromPoolRelationshipName = getTemplatePoolRelationshipName({
    schema,
    fieldName: relationshipSchema.name,
  });

  return {
    type: type ?? "relationship",
    name: name ?? relationshipSchema.name,
    label,
    pool:
      poolKind && peerSchema
        ? {
            kind: poolKind,
            defaultAllocatedObjectKind: peerSchema.kind as string,
            fromPoolRelationshipName,
          }
        : undefined,
    defaultValue: getRelationshipDefaultValue({
      objectData,
      objectTemplate,
      profiles,
      isFilterForm,
      relationshipName: relationshipSchema.name,
      schema,
      parentSchema,
      parentData,
    }),
    description: relationshipSchema.description ?? undefined,
    isBulkUpdate,
    relationship: relationshipSchema,
    disabled: !canEditField({
      fieldSchema: relationshipSchema,
      fieldData: objectData?.[relationshipSchema.name] as NodeRelationshipWithMetadata | undefined,
      isDefaultBranch,
      branchStatus,
    }),
    parent: getRelationshipParent(relationshipData ?? relationshipTemplate),
    rules: {
      required: !isFilterForm && !isBulkUpdate && !relationshipSchema.optional,
      validate: (formFieldValue: FormRelationshipValue) => {
        if (isFilterForm || isBulkUpdate) return true;

        if (relationshipSchema.cardinality === "many") {
          const validation = validateRelationshipMany(
            {
              isRequired: !relationshipSchema.optional,
              minCount: relationshipSchema.min_count,
              maxCount: relationshipSchema.max_count,
            },
            formFieldValue.value
          );
          return validation.success || validation.error;
        }

        if (relationshipSchema.optional) return true;
        return isRequired(formFieldValue) || "Required";
      },
    },
  };
};
