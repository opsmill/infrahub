import {
  type GetStagedSchemaChangeFromApiParams,
  getStagedAppliesFromApi,
  getStagedSchemaChangeFromApi,
} from "@/entities/schema-changes/api/get-staged-schema-change-from-api";
import { mapToStagedSchemaChange } from "@/entities/schema-changes/api/schema-change.mappers";
import type { StagedSchemaChange } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { getNextPageOffsets } from "@/entities/schema-changes/domain/rules/pages";
import {
  getSchemaChangeNode,
  throwOnGraphQLErrors,
} from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetStagedSchemaChangeParams = GetStagedSchemaChangeFromApiParams;

/**
 * The schema change staged on the branch, with every apply it holds, or null when the branch
 * stages none. Its state depends on its newest apply, and the API lists the applies oldest
 * first, so every page is read.
 */
export type GetStagedSchemaChange = (
  params: GetStagedSchemaChangeParams
) => Promise<StagedSchemaChange | null>;

export const getStagedSchemaChange: GetStagedSchemaChange = async (params) => {
  const { data, errors } = await getStagedSchemaChangeFromApi(params);
  throwOnGraphQLErrors(errors);

  const node = data?.InfrahubSchemaChange.edges[0]?.node;
  if (!node) return null;

  const location = { branchName: params.branchName, schemaChangeId: node.id };
  const offsets = getNextPageOffsets(node.steps.count, params.stepsLimit, params.stepsLimit);
  const nextPages = await Promise.all(
    offsets.map(async (offset) => {
      const page = await getStagedAppliesFromApi({ ...location, limit: params.stepsLimit, offset });
      throwOnGraphQLErrors(page.errors);
      return getSchemaChangeNode(page.data, location).steps.edges;
    })
  );

  return mapToStagedSchemaChange({
    ...node,
    steps: { ...node.steps, edges: [...node.steps.edges, ...nextPages.flat()] },
  });
};
