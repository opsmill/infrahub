import {
  RELATIONSHIP_BULK_ADD_PREFIX,
  RELATIONSHIP_BULK_REMOVE_PREFIX,
} from "@/shared/components/form/constants";
import type { FormFieldValue } from "@/shared/components/form/type";

import { getTemplatePoolRelationshipName } from "@/entities/nodes/object/domain/rules/get-template-pool-relationship-name";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

export type FormValues = Record<string, FormFieldValue>;

export interface BulkRelationshipField {
  relationshipName: string;
  action: "add" | "remove";
}

export interface PayloadField {
  name: string;
  initialValue?: FormFieldValue;
  relationship?: RelationshipSchema;
  bulkRelationship: BulkRelationshipField | null;
  isNumberAttribute: boolean;
  fromPoolRelationshipName?: string;
}

export interface RelationshipPayloadField extends PayloadField {
  relationship: RelationshipSchema;
}

export type ObjectPayload = Record<string, unknown>;

interface GetPayloadFieldParams {
  objectSchema: ModelSchema;
  initialValues: Readonly<Partial<FormValues>> | undefined;
  name: string;
}

export function getPayloadField({
  objectSchema,
  initialValues,
  name,
}: GetPayloadFieldParams): PayloadField | null {
  const attribute = objectSchema.attributes?.find((field) => field.name === name);
  const relationship = objectSchema.relationships?.find((field) => field.name === name);
  const parsedBulkRelationship = getBulkRelationship(name);
  const bulkRelationship =
    parsedBulkRelationship &&
    objectSchema.relationships?.some(
      (field) => field.name === parsedBulkRelationship.relationshipName
    )
      ? parsedBulkRelationship
      : null;

  if (!attribute && !relationship && !bulkRelationship) return null;

  const isNumberAttribute =
    attribute?.kind === ATTRIBUTE_KIND.NUMBER && !Array.isArray(attribute.enum);
  const canUseFromPoolRelationship = relationship !== undefined || isNumberAttribute;

  return {
    name,
    initialValue: initialValues?.[name],
    relationship,
    bulkRelationship,
    isNumberAttribute,
    fromPoolRelationshipName: canUseFromPoolRelationship
      ? getTemplatePoolRelationshipName({ schema: objectSchema, fieldName: name })
      : undefined,
  };
}

function getBulkRelationship(name: string): BulkRelationshipField | null {
  if (name.startsWith(RELATIONSHIP_BULK_ADD_PREFIX)) {
    return { relationshipName: name.slice(RELATIONSHIP_BULK_ADD_PREFIX.length), action: "add" };
  }
  if (name.startsWith(RELATIONSHIP_BULK_REMOVE_PREFIX)) {
    return {
      relationshipName: name.slice(RELATIONSHIP_BULK_REMOVE_PREFIX.length),
      action: "remove",
    };
  }
  return null;
}

export function isRelationshipField(field: PayloadField): field is RelationshipPayloadField {
  return field.relationship !== undefined;
}
