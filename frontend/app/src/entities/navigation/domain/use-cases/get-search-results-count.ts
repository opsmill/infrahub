import {
  type GetSearchResultsCountFromApiParams,
  getSearchResultsCountFromApi,
} from "@/entities/navigation/api/get-search-results-count-from-api";

export type GetSearchResultsCountParams = GetSearchResultsCountFromApiParams;

export type GetSearchResultsCountResult = number;

export type GetSearchResultsCount = (
  params: GetSearchResultsCountParams
) => Promise<GetSearchResultsCountResult>;

export const getSearchResultsCount: GetSearchResultsCount = async (params) => {
  const { data, errors } = await getSearchResultsCountFromApi(params);

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  return data.InfrahubSearchAnywhere.total_count;
};
