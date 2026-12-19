import {
  type DiscardStagedSchemaChangeFromApiParams,
  discardStagedSchemaChangeFromApi,
} from "@/entities/schema-changes/api/discard-staged-schema-change-from-api";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type DiscardStagedSchemaChangeParams = DiscardStagedSchemaChangeFromApiParams;

export type DiscardStagedSchemaChange = (params: DiscardStagedSchemaChangeParams) => Promise<void>;

export const discardStagedSchemaChange: DiscardStagedSchemaChange = async (params) => {
  const { data, errors } = await discardStagedSchemaChangeFromApi(params);
  throwOnGraphQLErrors(errors);

  if (!data?.SchemaChangeStagedDiscard?.ok) {
    throw new Error("The staged schema change was not discarded");
  }
};
