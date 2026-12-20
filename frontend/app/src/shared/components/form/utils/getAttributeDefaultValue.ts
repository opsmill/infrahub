import * as R from "remeda";

import { DEFAULT_FORM_FIELD_VALUE } from "@/shared/components/form/constants";
import type { ProfileData } from "@/shared/components/form/object-form";
import type {
  AttributeValueFromPool,
  AttributeValueFromProfile,
  AttributeValueFromTemplate,
  AttributeValueFromUser,
  FormAttributeValue,
} from "@/shared/components/form/type";
import { makePoolSource } from "@/shared/components/form/utils/make-pool-source";

import type {
  NodeAttributeWithMetadata,
  NodeCore,
  NodeFields,
  NodeFieldsWithMetadata,
  NodeObject,
  NodeRelationshipOne,
} from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import {
  FROM_RESOURCE_POOL_SUFFIX,
  NUMBER_POOL_KIND,
} from "@/entities/resource-manager/domain/model/pool";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";
import { isPoolSchema } from "@/entities/schema/domain/rules/is-pool-schema";
import { isTemplateSchema } from "@/entities/schema/domain/rules/is-template-schema";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

export type GetAttributeDefaultValueParams = {
  attributeSchema: AttributeSchema;
  objectData?: NodeFieldsWithMetadata;
  objectTemplate?: NodeObject | null;
  profiles?: Array<ProfileData>;
  isFilterForm?: boolean;
};

export function getAttributeDefaultValue({
  attributeSchema,
  objectData,
  objectTemplate,
  profiles = [],
  isFilterForm,
}: GetAttributeDefaultValueParams): FormAttributeValue {
  // Do not use profiles nor default values in filters
  if (isFilterForm) {
    return getDefaultValueFromUser(attributeSchema.name, objectData) ?? DEFAULT_FORM_FIELD_VALUE;
  }

  return (
    getDefaultValueFromUser(attributeSchema.name, objectData) ??
    getDefaultValueFromTemplate(attributeSchema.name, objectTemplate) ??
    getDefaultValueFromProfiles(attributeSchema.name, profiles) ??
    getDefaultValueFromTemplatePool(attributeSchema.name, objectData) ??
    getDefaultValueFromPool(attributeSchema.name, objectData) ??
    getDefaultValueFromSchema(attributeSchema)
  );
}

function getDefaultValueFromUser(
  fieldName: string,
  objectData?: NodeFieldsWithMetadata
): AttributeValueFromUser | AttributeValueFromPool | AttributeValueFromTemplate | null {
  if (!objectData) return null;

  const currentField = objectData[fieldName] as NodeAttributeWithMetadata | undefined;

  if (!currentField) return null;

  if (currentField.is_default || currentField.is_from_profile) {
    return null;
  }

  if (currentField.source && "__typename" in currentField.source) {
    const sourceKind = currentField.source.__typename as string;
    const { schema: sourceSchema } = getSchema(sourceKind);

    if (!sourceSchema) {
      return {
        source: { type: "user" },
        value: currentField.value,
      };
    }

    if (isPoolSchema(sourceSchema)) {
      return null;
    }

    if (isTemplateSchema(sourceSchema)) {
      return {
        source: {
          type: "template",
          label: getNodeLabel(currentField.source as NodeCore),
          kind: sourceKind,
          id: currentField.source.id as string,
        },
        value: currentField.value,
      };
    }

    if (sourceKind.includes("Pool")) {
      return null;
    }
  }

  return (
    getDefaultValueFromTemplatePool(fieldName, objectData) ?? {
      source: { type: "user" },
      value: currentField.value,
    }
  );
}

function getDefaultValueFromProfiles(
  fieldName: string,
  profiles: Array<ProfileData>
): AttributeValueFromProfile | null {
  // Get value from profiles depending on the priority
  const orderedProfiles = R.sortBy(
    profiles,
    (profile) => profile.profile_priority?.value ?? 0,
    (profile) => profile.id
  );

  const profileWithDefaultValueForField = R.find(orderedProfiles, (profile) => {
    const profileFieldData = profile[fieldName] as
      | Pick<NodeAttributeWithMetadata, "value">
      | undefined;

    if (!profileFieldData) return false;
    return profileFieldData.value !== null;
  });

  if (!profileWithDefaultValueForField) return null;

  return {
    source: {
      type: "profile",
      id: profileWithDefaultValueForField.id,
      label: getNodeLabel(profileWithDefaultValueForField),
      kind: profileWithDefaultValueForField.__typename,
    },
    value: (profileWithDefaultValueForField[fieldName] as Pick<NodeAttributeWithMetadata, "value">)
      .value as AttributeValueFromProfile["value"],
  };
}

function getDefaultValueFromTemplatePool(
  fieldName: string,
  objectData?: NodeFields
): AttributeValueFromPool | null {
  if (!objectData) return null;

  const fromResourcePoolRelationshipName = `${fieldName}${FROM_RESOURCE_POOL_SUFFIX}`;
  const fromResourcePoolRelationship = objectData[fromResourcePoolRelationshipName] as
    | NodeRelationshipOne
    | undefined;

  if (!fromResourcePoolRelationship?.node) return null;

  const poolNode = fromResourcePoolRelationship.node;

  return {
    source: makePoolSource({
      id: poolNode.id,
      label: getNodeLabel(poolNode),
      kind: poolNode.__typename,
    }),
    value: { from_pool: { id: poolNode.id } },
  };
}

function getDefaultValueFromPool(
  fieldName: string,
  objectData?: NodeFieldsWithMetadata
): AttributeValueFromPool | null {
  if (!objectData) return null;

  const currentField = objectData[fieldName] as NodeAttributeWithMetadata | undefined;
  if (!currentField) return null;

  const source = currentField.source;
  if (!source || !("__typename" in source) || !source.__typename?.match(/Pool$/g)) {
    return null;
  }

  if (!source.id) return null;

  const poolSource = makePoolSource({
    id: source.id,
    label: source.display_label || null,
    kind: source.__typename,
  });

  if (poolSource.kind === NUMBER_POOL_KIND) {
    return {
      source: poolSource,
      value: {
        from_pool: {
          id: source.id,
          number: typeof currentField.value === "number" ? currentField.value : null,
        },
      },
    };
  }

  return {
    source: poolSource,
    value: currentField.value as unknown as AttributeValueFromPool["value"],
  };
}

export function getDefaultValueFromTemplate(
  fieldName: string,
  objectTemplate?: NodeObject | null
): AttributeValueFromTemplate | AttributeValueFromPool | null {
  if (!objectTemplate) return null;

  const currentField = objectTemplate[fieldName] as NodeAttributeWithMetadata | undefined;

  if (!currentField) return null;

  if (currentField.value === null) {
    if (currentField.source?.__typename) {
      const { schema: sourceSchema } = getSchema(currentField.source.__typename);
      if (sourceSchema && isPoolSchema(sourceSchema)) {
        return {
          source: makePoolSource({
            fromTemplate: true,
            id: currentField.source.id,
            label: getNodeLabel(currentField.source),
            kind: currentField.source.__typename,
          }),
          value: { from_pool: { id: currentField.source.id } },
        };
      }
    }

    const templatePool = getDefaultValueFromTemplatePool(fieldName, objectTemplate);
    if (templatePool) {
      return {
        ...templatePool,
        source: { ...templatePool.source, fromTemplate: true },
      };
    }

    return null;
  }

  if (currentField.is_from_profile) return null;

  return {
    source: {
      type: "template",
      label: getNodeLabel(objectTemplate),
      kind: objectTemplate.__typename,
      id: objectTemplate.id,
    },
    value: currentField.value,
  };
}

function getDefaultValueFromSchema(attributeSchema: AttributeSchema): AttributeValueFromUser {
  return {
    source: { type: "schema" },
    value: attributeSchema.default_value as AttributeValueFromUser["value"],
  };
}
