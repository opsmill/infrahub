import {
  type GetSchemaChangeFromApiParams,
  getSchemaChangeFromApi,
  getSchemaChangeImpactStepsFromApi,
  getSchemaChangeStepsFromApi,
  type SchemaChangeResponse,
} from "@/entities/schema-changes/api/get-schema-change-from-api";
import { mapToSchemaChangeDetail } from "@/entities/schema-changes/api/schema-change.mappers";
import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import { getNextPageOffsets } from "@/entities/schema-changes/domain/rules/pages";
import {
  getSchemaChangeNode,
  throwOnGraphQLErrors,
} from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

import { readCompleteConnection } from "./read-complete-connection";

export interface GetSchemaChangeParams extends GetSchemaChangeFromApiParams {
  stepsLimit: number;
  /** The size of each page of steps after the first one, which holds `stepsLimit` steps. */
  stepsPageSize: number;
}

export type GetSchemaChangeResult = SchemaChangeDetail;

/**
 * The schema change with this ID, with every page of its steps: the API lists them oldest first, and
 * the state of a staged schema change depends on its newest apply.
 */
export type GetSchemaChange = (params: GetSchemaChangeParams) => Promise<GetSchemaChangeResult>;

export const getSchemaChange: GetSchemaChange = async ({ stepsPageSize, ...params }) => {
  const { data, errors } = await getSchemaChangeFromApi(params);
  throwOnGraphQLErrors(errors);

  const node = getSchemaChangeNode(data, params);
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
    impact: node.impact ? await readCompleteImpact(node.impact, params, stepsPageSize) : null,
    steps: { ...node.steps, edges: [...node.steps.edges, ...nextPages.flat()] },
  });
};

type Impact = NonNullable<
  SchemaChangeResponse["InfrahubSchemaChange"]["edges"][number]["node"]["impact"]
>;

async function readCompleteImpact(
  impact: Impact,
  params: GetSchemaChangeFromApiParams,
  stepsPageSize: number
): Promise<Impact> {
  const readSteps = async (
    stepsOffset: number,
    stepsLimit: number,
    migrationOffset = 0,
    validationOffset = 0
  ) => {
    const page = await getSchemaChangeImpactStepsFromApi({
      schemaChangeId: params.schemaChangeId,
      branchName: params.branchName,
      stepsOffset,
      stepsLimit,
      impactMigrationsLimit: params.impactMigrationsLimit,
      impactMigrationsOffset: migrationOffset,
      validationsLimit: params.validationsLimit,
      impactValidationsOffset: validationOffset,
      failingNodesLimit: params.failingNodesLimit,
    });
    throwOnGraphQLErrors(page.errors);
    const current = getSchemaChangeNode(page.data, params).impact;
    if (!current || current.id !== impact.id || current.calculated_at !== impact.calculated_at) {
      throw new Error("The impact changed while loading its steps.");
    }
    return current.steps;
  };
  const steps = await readCompleteConnection(impact.steps, (offset) =>
    readSteps(offset, stepsPageSize)
  );
  const edges = await Promise.all(
    steps.edges.map(async ({ node: step }, i) => {
      const readStep = async (migrationOffset: number, validationOffset: number) => {
        const page = await readSteps(i, 1, migrationOffset, validationOffset);
        const current = page.edges[0]?.node;
        if (current?.id !== step.id)
          throw new Error("The impact step changed while loading its results.");
        return current;
      };
      const [migrations, validations] = await Promise.all([
        readCompleteConnection(
          step.migrations,
          async (offset) => (await readStep(offset, step.validations.count)).migrations
        ),
        readCompleteConnection(
          step.validations,
          async (offset) => (await readStep(step.migrations.count, offset)).validations
        ),
      ]);
      return { node: { ...step, migrations, validations } };
    })
  );
  return { ...impact, steps: { ...steps, edges } };
}
