import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isFieldSetOnObjects } from "@/entities/schema/domain/rules/is-field-set-on-objects";
import { isProfileOrTemplateOwnAttribute } from "@/entities/schema/domain/rules/is-profile-or-template-own-attribute";
import { isProfileOrTemplateSchema } from "@/entities/schema/domain/rules/is-profile-or-template-schema";
import { isProfileSchema } from "@/entities/schema/domain/rules/is-profile-schema";

interface FieldLineageParams {
  schema: ModelSchema;
  fieldName: string;
  objectSchema?: ModelSchema | null;
}

export function getFieldLineageCapabilities({
  schema,
  fieldName,
  objectSchema,
}: FieldLineageParams) {
  if (!isProfileOrTemplateSchema(schema)) return { ownScope: "object", hasTarget: false } as const;
  if (isProfileOrTemplateOwnAttribute({ schema, fieldName }))
    return { ownScope: null, hasTarget: false } as const;
  return {
    ownScope: isProfileSchema(schema) ? "profile" : "template",
    hasTarget: !!objectSchema && isFieldSetOnObjects({ schema, objectSchema, fieldName }),
  } as const;
}
