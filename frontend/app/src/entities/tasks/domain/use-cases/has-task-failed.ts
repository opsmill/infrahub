import {
  TASK_STATE_CANCELLED,
  TASK_STATE_CRASHED,
  TASK_STATE_FAILED,
} from "@/entities/tasks/domain/model/task";
import { checkTaskDetails } from "@/entities/tasks/domain/use-cases/check-task-details";

export interface HasTaskFailedParams {
  taskId: string;
}

export async function hasTaskFailed({ taskId }: HasTaskFailedParams): Promise<boolean> {
  const count = await checkTaskDetails(
    { ids: [taskId], state: [TASK_STATE_FAILED, TASK_STATE_CRASHED, TASK_STATE_CANCELLED] },
    { silenceErrors: true }
  );

  return count > 0;
}
