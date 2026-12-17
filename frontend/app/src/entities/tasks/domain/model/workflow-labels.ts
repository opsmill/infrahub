import {
  BRANCH_MERGE_WORKFLOW,
  BRANCH_REBASE_WORKFLOW,
  BRANCH_VALIDATE_WORKFLOW,
} from "@/entities/tasks/domain/model/task";

export const WORKFLOW_LABELS: Record<string, string> = {
  "git-repository-add-read-write": "Import",
  "git-repository-add-read-only": "Import",
  "git-repository-import-object": "Import",
  "git-read-only-repository-import-last-commit": "Import",
  "git-repository-pull-read-only": "Import",
  "sync-git-repo-with-origin": "Sync",
  git_repositories_sync: "Sync",
  "generator-run": "Generator",
  "generator-definition-run": "Generator",
  "request-generator-definition-run": "Generator",
  "artifact-generate": "Artifacts",
  "artifact-definition-generate": "Artifacts",
  request_artifact_definitions_generate: "Artifacts",
  "git-repository-check-artifact-create": "Artifacts",
  [BRANCH_VALIDATE_WORKFLOW]: "Validate",
  [BRANCH_REBASE_WORKFLOW]: "Rebase",
  [BRANCH_MERGE_WORKFLOW]: "Merge",
  "branch-merge": "Merge",
  "git-repository-merge": "Merge",
  "create-branch": "Create branch",
  "branch-delete": "Delete branch",
  "request-check-definition-run": "Checks",
  "trigger-check-definition-run": "Checks",
  "user-check-definition-validation": "Checks",
  "git-repository-run-user-check": "Checks",
  // Removed from the backend; kept so tasks that ran before the removal keep their label.
  "git-repository-trigger-user-checks": "Checks",
  "git-repository-user-checks-definition-trigger": "Checks",
  "git-repository-trigger-internal-checks": "Checks",
  "git-repository-check-merge-conflict": "Checks",
  schema_validate_migrations: "Schema",
  "trigger-update-display-labels": "Display labels",
  "trigger-update-hfid": "HFID",
};

export const WORKFLOW_PREFIX_LABELS: [prefix: string, label: string][] = [
  ["proposed-change", "Proposed change"],
  ["computed-attribute", "Computed attribute"],
  ["computed_attribute", "Computed attribute"],
  ["trigger_update_python_computed_attributes", "Computed attribute"],
  ["webhook", "Webhook"],
];
