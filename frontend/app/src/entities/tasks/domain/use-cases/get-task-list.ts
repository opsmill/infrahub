import {
  type GetTaskListFromApiParams,
  getTaskListFromApi,
  type TaskRequestOptions,
} from "@/entities/tasks/api/get-task-list-from-api";

export type GetTaskListParams = GetTaskListFromApiParams;

export const getTaskList = async (params?: GetTaskListParams, options?: TaskRequestOptions) => {
  const { data, errors } = await getTaskListFromApi(params, options);

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  return data.InfrahubTask.edges.map(({ node }) => node).filter((n) => !!n);
};
