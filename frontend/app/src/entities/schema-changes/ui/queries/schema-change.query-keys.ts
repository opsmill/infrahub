import type { GetBeforeMergeFailingNodesParams } from "@/entities/schema-changes/domain/use-cases/get-before-merge-failing-nodes";
export interface SchemaChangeListKeyParams {
  branchName: string;
  limit: number;
}

export interface BranchKeyParams {
  branchName: string;
}

export interface SchemaChangeKeyParams {
  branchName: string;
  schemaChangeId: string;
}

export interface SchemaChangePageKeyParams extends SchemaChangeKeyParams {
  limit: number;
  offset: number;
}

export interface SchemaChangeOperationMigrationsKeyParams extends SchemaChangePageKeyParams {
  position: number;
}

export interface SchemaChangeStepMigrationsKeyParams extends SchemaChangePageKeyParams {
  stepId: string;
}

export interface BeforeMergeNextPagesKeyParams extends BranchKeyParams {
  resultId: string | undefined;
  status: string | undefined;
  calculatedAt: string | undefined;
  offsets: number[];
}

export type BeforeMergeFailingNodesKeyParams = Omit<GetBeforeMergeFailingNodesParams, "limit">;

export interface OperationCountsKeyParams {
  branchName: string;
  schemaChangeIds: string[];
}

export interface ApplyProgressKeyParams extends SchemaChangeKeyParams {
  stepId: string;
}

export const schemaChangesQueryKeys = {
  all: ["schema-changes"] as const,
  branch: (branchName: string) => [...schemaChangesQueryKeys.all, branchName] as const,
  staged: ({ branchName }: BranchKeyParams) =>
    [...schemaChangesQueryKeys.branch(branchName), "staged"] as const,
  beforeMerge: ({ branchName }: BranchKeyParams) =>
    [...schemaChangesQueryKeys.branch(branchName), "before-merge"] as const,
  beforeMergeNextSteps: ({ branchName, ...result }: BeforeMergeNextPagesKeyParams) =>
    [...schemaChangesQueryKeys.beforeMerge({ branchName }), "next-steps", result] as const,
  beforeMergeNextDataValidations: ({ branchName, ...result }: BeforeMergeNextPagesKeyParams) =>
    [
      ...schemaChangesQueryKeys.beforeMerge({ branchName }),
      "next-data-validations",
      result,
    ] as const,
  mergeApplication: ({ branchName }: BranchKeyParams) =>
    [...schemaChangesQueryKeys.branch(branchName), "merge-application"] as const,

  beforeMergeFailingNodes: ({
    branchName,
    ...page
  }: Omit<BeforeMergeFailingNodesKeyParams, "offset">) =>
    [...schemaChangesQueryKeys.beforeMerge({ branchName }), "failing-nodes", page] as const,
  applyProgress: ({ stepId, ...params }: ApplyProgressKeyParams) =>
    [...schemaChangesQueryKeys.schemaChange(params), "apply-progress", { stepId }] as const,
  operationCounts: ({ branchName, ...params }: OperationCountsKeyParams) =>
    [...schemaChangesQueryKeys.branch(branchName), "operation-counts", params] as const,
  list: ({ branchName, ...params }: SchemaChangeListKeyParams) =>
    [...schemaChangesQueryKeys.branch(branchName), "list", params] as const,
  failedLoads: ({ branchName, ...params }: SchemaChangeListKeyParams) =>
    [...schemaChangesQueryKeys.branch(branchName), "failed-loads", params] as const,
  listToMerge: ({ branchName, ...params }: SchemaChangeListKeyParams) =>
    [...schemaChangesQueryKeys.branch(branchName), "list-to-merge", params] as const,
  schemaVersion: ({ branchName }: BranchKeyParams) =>
    [...schemaChangesQueryKeys.branch(branchName), "schema-version"] as const,
  schemaChange: ({ branchName, ...params }: SchemaChangeKeyParams) =>
    [...schemaChangesQueryKeys.branch(branchName), "schema-change", params] as const,
  detail: (params: SchemaChangeKeyParams) =>
    [...schemaChangesQueryKeys.schemaChange(params), "detail"] as const,
  operationPages: (params: SchemaChangeKeyParams) =>
    [...schemaChangesQueryKeys.schemaChange(params), "operations"] as const,
  operations: ({ limit, offset, ...params }: SchemaChangePageKeyParams) =>
    [...schemaChangesQueryKeys.operationPages(params), { limit, offset }] as const,
  operationMigrations: ({
    position,
    limit,
    offset,
    ...params
  }: SchemaChangeOperationMigrationsKeyParams) =>
    [
      ...schemaChangesQueryKeys.operationPages(params),
      "migrations",
      { position, limit, offset },
    ] as const,
  stepMigrations: ({ stepId, limit, offset, ...params }: SchemaChangeStepMigrationsKeyParams) =>
    [
      ...schemaChangesQueryKeys.schemaChange(params),
      "step-migrations",
      { stepId, limit, offset },
    ] as const,
} as const;
