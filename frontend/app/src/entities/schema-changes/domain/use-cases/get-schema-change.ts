import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";

import {
  type GetSchemaChangeFromApiParams,
  getSchemaChangeFromApi,
  getSchemaChangeStepsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-from-api";
import { mapToSchemaChangeDetail } from "@/entities/schema-changes/api/schema-change.mappers";
import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import { getNextPageOffsets } from "@/entities/schema-changes/domain/rules/pages";
import {
  getSchemaChangeNode,
  throwOnGraphQLErrors,
} from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export interface GetSchemaChangeParams extends GetSchemaChangeFromApiParams {
  stepsLimit: number;
  /** The size of each page of steps after the first one, which holds `stepsLimit` steps. */
  stepsPageSize: number;
}

export type GetSchemaChangeResult = SchemaChangeDetail;

/**
 * The schema change with this ID. Every step of a staged schema change is an apply, its state
 * depends on the newest one and the API lists them oldest first, so all its pages are read.
 */
export type GetSchemaChange = (params: GetSchemaChangeParams) => Promise<GetSchemaChangeResult>;

export const getSchemaChange: GetSchemaChange = async ({ stepsPageSize, ...params }) => {
  const { data, errors } = await getSchemaChangeFromApi(params);
  throwOnGraphQLErrors(errors);

  const node = getSchemaChangeNode(data, params);
  if (node.status !== SchemaChangeStatus.STAGED) return mapToSchemaChangeDetail(node);

  const offsets = getNextPageOffsets(node.steps.count, params.stepsLimit, stepsPageSize);
  const nextPages = await Promise.all(
    offsets.map(async (stepsOffset) => {
      const page = await getSchemaChangeStepsFromApi({
        branchName: params.branchName,
        schemaChangeId: params.schemaChangeId,
        stepsLimit: stepsPageSize,
        stepsOffset,
        stepMigrationsLimit: params.stepMigrationsLimit,
        validationsLimit: params.validationsLimit,
        failingNodesLimit: params.failingNodesLimit,
      });
      throwOnGraphQLErrors(page.errors);
      return getSchemaChangeNode(page.data, params).steps.edges;
    })
  );

  return mapToSchemaChangeDetail({
    ...node,
    steps: { ...node.steps, edges: [...node.steps.edges, ...nextPages.flat()] },
  });
};
