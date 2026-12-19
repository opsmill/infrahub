import {
  mapToBeforeMergeDataValidations,
  mapToBeforeMergeResult,
  mapToBeforeMergeStep,
} from "@/entities/schema-changes/api/before-merge-result.mappers";
import {
  type GetBeforeMergeDataValidationsFromApiParams,
  getBeforeMergeDataValidationsFromApi,
} from "@/entities/schema-changes/api/get-before-merge-data-validations-from-api";
import {
  type GetBeforeMergeResultFromApiParams,
  getBeforeMergeResultFromApi,
} from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import type { BeforeMergeStepsResponse } from "@/entities/schema-changes/api/get-before-merge-steps-from-api";
import {
  type GetBeforeMergeStepsFromApiParams,
  getBeforeMergeStepsFromApi,
} from "@/entities/schema-changes/api/get-before-merge-steps-from-api";
import type {
  BeforeMergeResult,
  BeforeMergeStep,
  BeforeMergeValidation,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import { BeforeMergeResultReplacedError } from "@/entities/schema-changes/domain/model/before-merge-result-replaced-error";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

import { readCompleteConnection } from "./read-complete-connection";

type StepConnection = NonNullable<
  BeforeMergeStepsResponse["InfrahubSchemaChangeBeforeMergeResult"]
>["steps"];

async function completeStepOutcomes(
  resultId: string,
  steps: StepConnection,
  params: GetBeforeMergeStepsFromApiParams
): Promise<StepConnection> {
  const edges = await Promise.all(
    steps.edges.map(async ({ node }, index) => {
      const readStep = async (migrationsOffset: number, validationsOffset: number) => {
        const { data, errors } = await getBeforeMergeStepsFromApi({
          ...params,
          limit: 1,
          offset: params.offset + index,
          migrationsOffset,
          validationsOffset,
        });
        throwOnGraphQLErrors(errors);
        const result = data?.InfrahubSchemaChangeBeforeMergeResult;
        const step = result?.steps.edges[0]?.node;
        if (result?.id !== resultId || step?.id !== node.id)
          throw new BeforeMergeResultReplacedError();
        return step;
      };
      const [migrations, validations] = await Promise.all([
        readCompleteConnection(
          node.migrations,
          async (offset) => (await readStep(offset, node.validations.count)).migrations
        ),
        readCompleteConnection(
          node.validations,
          async (offset) => (await readStep(node.migrations.count, offset)).validations
        ),
      ]);
      return { node: { ...node, migrations, validations } };
    })
  );
  return { ...steps, edges };
}

export type GetBeforeMergeResultParams = GetBeforeMergeResultFromApiParams;

/** The last check of a merge of the branch into the default branch, or null when none is stored. */
export type GetBeforeMergeResult = (
  params: GetBeforeMergeResultParams
) => Promise<BeforeMergeResult | null>;

export const getBeforeMergeResult: GetBeforeMergeResult = async (params) => {
  const { data, errors } = await getBeforeMergeResultFromApi(params);
  throwOnGraphQLErrors(errors);

  const result = data?.InfrahubSchemaChangeBeforeMergeResult;
  if (!result) return null;
  const steps = await completeStepOutcomes(result.id, result.steps, {
    ...params,
    offset: 0,
    limit: params.stepsLimit,
  });
  return mapToBeforeMergeResult({ ...result, steps });
};

export interface GetBeforeMergeNextStepsParams
  extends Omit<GetBeforeMergeStepsFromApiParams, "offset"> {
  resultId: string;
  offsets: number[];
}

/**
 * The steps of the result on the pages at these offsets, in their order. Throws
 * BeforeMergeResultReplacedError when a page comes from a result that replaced this one.
 */
export type GetBeforeMergeNextSteps = (
  params: GetBeforeMergeNextStepsParams
) => Promise<BeforeMergeStep[]>;

export const getBeforeMergeNextSteps: GetBeforeMergeNextSteps = async ({
  resultId,
  offsets,
  ...params
}) => {
  const pages = await Promise.all(
    offsets.map(async (offset) => {
      const { data, errors } = await getBeforeMergeStepsFromApi({ ...params, offset });
      throwOnGraphQLErrors(errors);
      const result = data?.InfrahubSchemaChangeBeforeMergeResult;
      if (result?.id !== resultId) throw new BeforeMergeResultReplacedError();
      const steps = await completeStepOutcomes(resultId, result.steps, { ...params, offset });
      return steps.edges.map(({ node }) => mapToBeforeMergeStep(node));
    })
  );
  return pages.flat();
};

export interface GetBeforeMergeNextDataValidationsParams
  extends Omit<GetBeforeMergeDataValidationsFromApiParams, "offset"> {
  resultId: string;
  offsets: number[];
}

/**
 * The data validations of the result on the pages at these offsets, in their order. Throws
 * BeforeMergeResultReplacedError when a page comes from a result that replaced this one.
 */
export type GetBeforeMergeNextDataValidations = (
  params: GetBeforeMergeNextDataValidationsParams
) => Promise<BeforeMergeValidation[]>;

export const getBeforeMergeNextDataValidations: GetBeforeMergeNextDataValidations = async ({
  resultId,
  offsets,
  ...params
}) => {
  const pages = await Promise.all(
    offsets.map(async (offset) => {
      const { data, errors } = await getBeforeMergeDataValidationsFromApi({ ...params, offset });
      throwOnGraphQLErrors(errors);
      const page = data ? mapToBeforeMergeDataValidations(data) : null;
      if (page?.resultId !== resultId) throw new BeforeMergeResultReplacedError();
      return page.validations.items;
    })
  );
  return pages.flat();
};
