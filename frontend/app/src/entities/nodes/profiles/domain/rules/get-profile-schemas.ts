import type {
  GenericSchema,
  NodeSchema,
  ProfileSchema,
} from "@/entities/schema/domain/model/schema";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

/** The schemas of the profiles that a node of this kind can use: its own and those of the generics it inherits from. */
export function getProfileSchemas(schema: NodeSchema): ProfileSchema[] {
  return [schema.kind, ...(schema.inherit_from ?? [])]
    .map((kind) => {
      const normalizedKind = kind?.replace("Template", ""); // Remove prefix to query template profiles correctly
      return getSchema(normalizedKind).schema as GenericSchema | null;
    })
    .filter((genericSchema) => genericSchema?.generate_profile)
    .map(
      (genericSchema) => getSchema(`Profile${genericSchema!.kind}`).schema as ProfileSchema | null
    )
    .filter((profileSchema) => !!profileSchema);
}
