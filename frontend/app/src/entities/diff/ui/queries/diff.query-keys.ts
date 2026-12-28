import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

type TreeQueryKeyParams = {
  branchName: string;
  filters?: unknown;
  proposedChangeId?: string;
};

export const treeQueryKeys = {
  all: ["diff-tree"] as const,
  allWithContext: ({ branchName, filters, proposedChangeId }: TreeQueryKeyParams) =>
    [...treeQueryKeys.all, branchName, filters, proposedChangeId] as const,
};

type DiffSummaryKeyParams = {
  branch?: string | null;
  filters?: unknown;
  proposedChangeId?: string | null;
};

export const diffSummaryKeys = {
  all: ["diff-summary"] as const,
  detail: ({ branch, filters, proposedChangeId }: DiffSummaryKeyParams) =>
    [...diffSummaryKeys.all, branch, filters, proposedChangeId] as const,
};

export const updateDiffMutationKeys = {
  all: ["update-diff"] as const,
};

export const proposedChangeValidatorsKeys = {
  all: ["proposed-change-validators"] as const,
  allWithinProposedChange: (proposedChangeId: string) =>
    [...proposedChangeValidatorsKeys.all, proposedChangeId] as const,
};

/** Outside the validators keys, so refreshing the validators keeps the runs requested from the page. */
export const requestedRunsKeys = {
  preMerge: (proposedChangeId: string) => ["requested-pre-merge", proposedChangeId] as const,
  all: ["proposed-change-requested-runs"] as const,
  ofProposedChange: (proposedChangeId: string) =>
    [...requestedRunsKeys.all, proposedChangeId] as const,
};

export const artifactsDiffKeys = {
  all: ["artifacts-diff"] as const,
  list: (branch: string) => [...artifactsDiffKeys.all, branch] as const,
};

export const filesDiffKeys = {
  all: ["files-diff"] as const,
  list: (branch: string) => [...filesDiffKeys.all, branch] as const,
};

type FileKeyParams = {
  repositoryId: string;
  filePath: string;
  commit?: string;
};

export const fileKeys = {
  all: ["file"] as const,
  detail: ({ repositoryId, filePath, commit }: FileKeyParams) =>
    [...fileKeys.all, repositoryId, filePath, commit] as const,
};

type DiffCommentsKeyParams = {
  proposedChangeId: string;
  objectPath: string;
};

export const diffCommentsKeys = {
  all: [...objectQueryKeys.all, "diff-comments"] as const,
  detail: (params: DiffCommentsKeyParams) => [...diffCommentsKeys.all, "detail", params] as const,
};

type DiffThreadKeyParams = {
  proposedChangeId: string;
  objectPath: string;
};

export const diffThreadKeys = {
  all: [...objectQueryKeys.all, "diff-thread"] as const,
  detail: (params: DiffThreadKeyParams) => [...diffThreadKeys.all, "detail", params] as const,
};

type ArtifactContentDiffKeyParams = {
  proposedChangeId: string;
};

export const artifactContentDiffKeys = {
  all: [...objectQueryKeys.all, "artifact-content-diff"] as const,
  detail: (params: ArtifactContentDiffKeyParams) =>
    [...artifactContentDiffKeys.all, "detail", params] as const,
};

type FileContentDiffKeyParams = {
  proposedChangeId: string;
};

export const fileContentDiffKeys = {
  all: [...objectQueryKeys.all, "file-content-diff"] as const,
  detail: (params: FileContentDiffKeyParams) =>
    [...fileContentDiffKeys.all, "detail", params] as const,
};

type ValidatorDetailsKeyParams = {
  validatorId: string;
  checksOffset?: number;
  checksLimit?: number;
  checkIds?: string[];
  revision: string;
};

export const validatorDetailsKeys = {
  all: ["validator-details"] as const,
  detail: (params: ValidatorDetailsKeyParams) =>
    [...validatorDetailsKeys.all, "detail", params] as const,
};
