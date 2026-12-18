import {
  mapToBeforeMergeDataValidations,
  mapToBeforeMergeResult,
} from "@/entities/schema-changes/api/before-merge-result.mappers";
import {
  type GetBeforeMergeDataValidationsFromApiParams,
  getBeforeMergeDataValidationsFromApi,
} from "@/entities/schema-changes/api/get-before-merge-data-validations-from-api";
import {
  type GetBeforeMergeResultFromApiParams,
  getBeforeMergeResultFromApi,
} from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import type {
  BeforeMergeResult,
  BeforeMergeStep,
  BeforeMergeValidation,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetBeforeMergeResultParams = GetBeforeMergeResultFromApiParams;

/** The last check of a merge of the branch into the default branch, or null when none is stored. */
export type GetBeforeMergeResult = (
  params: GetBeforeMergeResultParams
) => Promise<BeforeMergeResult | null>;

export const getBeforeMergeResult: GetBeforeMergeResult = async (params) => {
  const { data, errors } = await getBeforeMergeResultFromApi(params);
  throwOnGraphQLErrors(errors);

  const result = data?.InfrahubSchemaChangeBeforeMergeResult;
  return result ? mapToBeforeMergeResult(result) : null;
};

export interface GetBeforeMergeNextStepsParams
  extends Omit<GetBeforeMergeResultFromApiParams, "stepsOffset"> {
  resultId: string;
  offsets: number[];
}

/**
 * The steps of the result on the pages at these offsets, in their order. A page read from a result
 * that replaced this one adds no step.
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
    offsets.map(async (stepsOffset) => {
      const result = await getBeforeMergeResult({ ...params, stepsOffset });
      return result?.id === resultId ? result.steps.items : [];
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
 * The data validations of the result on the pages at these offsets, in their order. A page read
 * from a result that replaced this one adds no validation.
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
      return page?.resultId === resultId ? page.validations.items : [];
    })
  );
  return pages.flat();
};
