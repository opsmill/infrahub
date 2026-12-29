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
import { isFailedApplyStatus } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { getSchemaChangeNode } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

import { readCompleteConnection } from "./read-complete-connection";

export interface GetSchemaChangeParams extends GetSchemaChangeFromApiParams {
  stepsLimit: number;
  /** The size of each page of steps after the first one, which holds `stepsLimit` steps. */
  stepsPageSize: number;
  failedApplyMigrationsLimit: number;
}

export type GetSchemaChangeResult = SchemaChangeDetail;

/**
 * The schema change with this ID, with every page of its steps: the API lists them oldest first, and
 * the state of a staged schema change depends on its newest apply.
 */
export type GetSchemaChange = (params: GetSchemaChangeParams) => Promise<GetSchemaChangeResult>;

export const getSchemaChange: GetSchemaChange = async ({
  stepsPageSize,
  failedApplyMigrationsLimit,
  ...params
}) => {
  const { data } = await getSchemaChangeFromApi(params);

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
      return getSchemaChangeNode(page.data, params).steps.edges;
    })
  );

  const allSteps = [...node.steps.edges, ...nextPages.flat()];
  const [impact, edges] = await Promise.all([
    node.impact ? readCompleteImpact(node.impact, params, stepsPageSize) : null,
    Promise.all(
      allSteps.map(({ node: step }, index) =>
        readApplicationStep(step, index, params, failedApplyMigrationsLimit)
      )
    ),
  ]);
  return mapToSchemaChangeDetail({ ...node, impact, steps: { ...node.steps, edges } });
};

type ApplicationStep =
  SchemaChangeResponse["InfrahubSchemaChange"]["edges"][number]["node"]["steps"]["edges"][number]["node"];

async function readApplicationStep(
  step: ApplicationStep,
  index: number,
  params: GetSchemaChangeFromApiParams,
  failedApplyMigrationsLimit: number
) {
  const app = step.application;
  if (!app) return { node: step };
  const readStep = async (
    stepMigrationsOffset: number,
    finalValidationsOffset: number,
    stepMigrationsLimit = params.stepMigrationsLimit
  ) => {
    const response = await getSchemaChangeStepsFromApi({
      branchName: params.branchName,
      schemaChangeId: params.schemaChangeId,
      stepsLimit: 1,
      stepsOffset: index,
      stepMigrationsOffset,
      finalValidationsOffset,
      stepMigrationsLimit,
      validationsLimit: params.validationsLimit,
      failingNodesLimit: params.failingNodesLimit,
    });
    const current = getSchemaChangeNode(response.data, params).steps.edges[0]?.node;
    if (
      current?.id !== step.id ||
      current.application?.id !== app.id ||
      current.application.updated_at !== app.updated_at
    ) {
      throw new Error("The run changed while its history was loading. Try again.");
    }
    return { migrations: current.migrations, validations: current.application.final_validations };
  };
  const failedApply = app.type === "APPLY" && isFailedApplyStatus(app.status);
  const [migrations, final_validations] = await Promise.all([
    failedApply
      ? readCompleteConnection(
          step.migrations,
          async (offset) =>
            (await readStep(offset, app.final_validations.count, failedApplyMigrationsLimit))
              .migrations
        )
      : step.migrations,
    readCompleteConnection(
      app.final_validations,
      async (offset) => (await readStep(step.migrations.count, offset)).validations
    ),
  ]);
  return { node: { ...step, migrations, application: { ...app, final_validations } } };
}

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
    const current = getSchemaChangeNode(page.data, params).impact;
    if (!current || current.id !== impact.id || current.calculated_at !== impact.calculated_at) {
      throw new Error("The impact changed while the results were loading. Try again.");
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
          throw new Error("The impact changed while the results were loading. Try again.");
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
