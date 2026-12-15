import {
  type ApplyStagedSchemaChangeFromApiParams,
  applyStagedSchemaChangeFromApi,
} from "@/entities/schema-changes/api/apply-staged-schema-change-from-api";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type ApplyStagedSchemaChangeParams = ApplyStagedSchemaChangeFromApiParams;

/** Starts the apply of the reviewed staged schema change and gives the ID of its task. */
export type ApplyStagedSchemaChange = (
  params: ApplyStagedSchemaChangeParams
) => Promise<string | null>;

export const applyStagedSchemaChange: ApplyStagedSchemaChange = async (params) => {
  const { data, errors } = await applyStagedSchemaChangeFromApi(params);
  throwOnGraphQLErrors(errors);

  return data?.SchemaChangeStagedApply?.task?.id ?? null;
};
