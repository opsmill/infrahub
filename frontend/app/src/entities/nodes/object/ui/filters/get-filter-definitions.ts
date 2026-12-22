import { sortByOrderWeight } from "@/shared/utils/common";

import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import { ALL_METADATA_FILTERS } from "@/entities/nodes/object/domain/model/metadata-filter-definitions";
import { getAttributesVisibleInListView } from "@/entities/nodes/object/domain/rules/get-attributes-visible-in-list-view";
import { getRelationshipsVisibleInListView } from "@/entities/nodes/object/domain/rules/get-relationships-visible-in-list-view";
import { isFromResourcePoolRelationship } from "@/entities/nodes/object/domain/rules/is-from-resource-pool-relationship";
import {
  GLOBAL_PERMISSION_OBJECT,
  OBJECT_PERMISSION_OBJECT,
} from "@/entities/permission/domain/model/permission";
import {
  ACCOUNT_GROUP_OBJECT,
  ACCOUNT_OBJECT,
  ACCOUNT_ROLE_OBJECT,
} from "@/entities/role-manager/domain/model/account";
import { APPLIES_TO_ATTRIBUTE } from "@/entities/role-manager/domain/model/applies-to";
import {
  ACCOUNT_TABLE_ATTRIBUTES,
  ACCOUNT_TABLE_RELATIONSHIPS,
  GLOBAL_PERMISSIONS_TABLE_ATTRIBUTES,
  GLOBAL_PERMISSIONS_TABLE_RELATIONSHIPS,
  GROUP_TABLE_ATTRIBUTES,
  GROUP_TABLE_RELATIONSHIPS,
  OBJECT_PERMISSION_TABLE_ATTRIBUTES,
  OBJECT_PERMISSION_TABLE_RELATIONSHIPS,
  ROLE_TABLE_ATTRIBUTES,
  ROLE_TABLE_RELATIONSHIPS,
} from "@/entities/role-manager/domain/model/role-manager-table-fields";
import { getDecisionOptions } from "@/entities/role-manager/domain/use-cases/get-decision-options";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";

export function mapFieldToDefinition(
  schemaKind: ModelSchema["kind"] | undefined,
  field: AttributeSchema | RelationshipSchema,
  isExactMatch?: boolean
): FilterDefinition {
  if (isRelationshipSchema(field)) {
    return { type: "relationship", schema: field };
  }

  if (field.name === APPLIES_TO_ATTRIBUTE && schemaKind === OBJECT_PERMISSION_OBJECT) {
    return { type: "permission-applies-to", schema: field };
  }

  const decisionOptions = getDecisionOptions(schemaKind, field.name);

  if (decisionOptions) {
    return { type: "permission-decision", schema: field, options: decisionOptions };
  }

  return {
    type: "attribute",
    schema: field,
    isExactMatch,
    // A table without a kind lists rows that are not nodes, so its columns have no owner and no source.
    hasLineageMetadataFilters: Boolean(schemaKind),
  };
}

function getOrderedFieldDefinitions(
  schemaKind: ModelSchema["kind"],
  fields: Array<AttributeSchema | RelationshipSchema>
): FilterDefinition[] {
  return sortByOrderWeight(fields).map((field) => mapFieldToDefinition(schemaKind, field));
}

function getDefaultObjectFieldDefinitions(schema: ModelSchema): FilterDefinition[] {
  const attributes = getAttributesVisibleInListView(schema.attributes ?? []);
  const relationships = getRelationshipsVisibleInListView(schema.relationships ?? []).filter(
    (relationship) => !isFromResourcePoolRelationship(relationship.name)
  );

  return getOrderedFieldDefinitions(schema.kind, [...attributes, ...relationships]);
}

function getDefinitionsFromFieldNames(
  schema: ModelSchema,
  {
    attributesVisible,
    relationshipsVisible,
  }: {
    attributesVisible: string[];
    relationshipsVisible: string[];
  }
): FilterDefinition[] {
  const attributeNames = new Set(attributesVisible);
  const relationshipNames = new Set(relationshipsVisible);

  return getOrderedFieldDefinitions(schema.kind, [
    ...(schema.attributes ?? []).filter(({ name }) => attributeNames.has(name)),
    ...(schema.relationships ?? []).filter(({ name }) => relationshipNames.has(name)),
  ]);
}

function getFilterDefinitionsFromSchemaFields(schema: ModelSchema): FilterDefinition[] {
  if (isOfKind(OBJECT_PERMISSION_OBJECT, schema)) {
    return getDefinitionsFromFieldNames(schema, {
      attributesVisible: OBJECT_PERMISSION_TABLE_ATTRIBUTES,
      relationshipsVisible: OBJECT_PERMISSION_TABLE_RELATIONSHIPS,
    });
  }

  if (isOfKind(GLOBAL_PERMISSION_OBJECT, schema)) {
    return getDefinitionsFromFieldNames(schema, {
      attributesVisible: GLOBAL_PERMISSIONS_TABLE_ATTRIBUTES,
      relationshipsVisible: GLOBAL_PERMISSIONS_TABLE_RELATIONSHIPS,
    });
  }

  if (isOfKind(ACCOUNT_ROLE_OBJECT, schema)) {
    return getDefinitionsFromFieldNames(schema, {
      attributesVisible: ROLE_TABLE_ATTRIBUTES,
      relationshipsVisible: ROLE_TABLE_RELATIONSHIPS,
    });
  }

  if (isOfKind(ACCOUNT_OBJECT, schema)) {
    return getDefinitionsFromFieldNames(schema, {
      attributesVisible: ACCOUNT_TABLE_ATTRIBUTES,
      relationshipsVisible: ACCOUNT_TABLE_RELATIONSHIPS,
    });
  }

  if (isOfKind(ACCOUNT_GROUP_OBJECT, schema)) {
    return getDefinitionsFromFieldNames(schema, {
      attributesVisible: GROUP_TABLE_ATTRIBUTES,
      relationshipsVisible: GROUP_TABLE_RELATIONSHIPS,
    });
  }

  return getDefaultObjectFieldDefinitions(schema);
}

export function getFilterDefinitions(schema: ModelSchema): FilterDefinition[] {
  return [...getFilterDefinitionsFromSchemaFields(schema), ...ALL_METADATA_FILTERS];
}
