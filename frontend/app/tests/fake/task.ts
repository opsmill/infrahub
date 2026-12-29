import type { getTaskList } from "@/entities/tasks/domain/use-cases/get-task-list";

type TaskListRow = Awaited<ReturnType<typeof getTaskList>>[number];

export const generateTaskListRow = (overrides: Partial<TaskListRow> = {}): TaskListRow => ({
  id: "task-1",
  title: "Clean up deadlocks",
  branch: "main",
  state: "COMPLETED",
  progress: null,
  workflow: "clean-up-deadlocks",
  workflow_type: "INTERNAL",
  updated_at: "2026-12-04T11:00:00+00:00",
  related_nodes: [],
  ...overrides,
});
