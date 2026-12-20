import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isProfileSchema } from "@/entities/schema/domain/rules/is-profile-schema";
import { isTemplateSchema } from "@/entities/schema/domain/rules/is-template-schema";

export const isProfileOrTemplateSchema = (schema: ModelSchema): boolean =>
  isProfileSchema(schema) || isTemplateSchema(schema);
