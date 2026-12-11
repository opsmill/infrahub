import { ARTIFACT_CHECK_WORKFLOWS } from "@/entities/tasks/domain/model/task";

export function isArtifactCheckWorkflow(workflow?: string | null): boolean {
  return !!workflow && ARTIFACT_CHECK_WORKFLOWS.includes(workflow);
}
