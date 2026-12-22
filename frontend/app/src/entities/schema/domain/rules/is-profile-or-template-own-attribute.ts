import {
  PROFILE_NAME_ATTRIBUTE,
  PROFILE_PRIORITY_ATTRIBUTE,
  TEMPLATE_NAME_ATTRIBUTE,
} from "@/entities/schema/domain/model/profile-template-attributes";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isProfileSchema } from "@/entities/schema/domain/rules/is-profile-schema";
import { isTemplateSchema } from "@/entities/schema/domain/rules/is-template-schema";

const PROFILE_OWN_ATTRIBUTES = [PROFILE_NAME_ATTRIBUTE, PROFILE_PRIORITY_ATTRIBUTE];
const TEMPLATE_OWN_ATTRIBUTES = [TEMPLATE_NAME_ATTRIBUTE];

interface IsProfileOrTemplateOwnAttributeParams {
  schema: ModelSchema;
  fieldName: string;
}

export function isProfileOrTemplateOwnAttribute({
  schema,
  fieldName,
}: IsProfileOrTemplateOwnAttributeParams): boolean {
  if (isProfileSchema(schema)) return PROFILE_OWN_ATTRIBUTES.includes(fieldName);
  if (isTemplateSchema(schema)) return TEMPLATE_OWN_ATTRIBUTES.includes(fieldName);
  return false;
}
