import {
  type DiscardStagedSchemaChangeFromApiParams,
  discardStagedSchemaChangeFromApi,
} from "@/entities/schema-changes/api/discard-staged-schema-change-from-api";

export type DiscardStagedSchemaChangeParams = DiscardStagedSchemaChangeFromApiParams;

export type DiscardStagedSchemaChange = (params: DiscardStagedSchemaChangeParams) => Promise<void>;

export const discardStagedSchemaChange: DiscardStagedSchemaChange = async (params) => {
  const { data } = await discardStagedSchemaChangeFromApi(params);

  if (!data?.SchemaChangeStagedDiscard?.ok) {
    throw new Error("The staged schema change was not discarded");
  }
};
