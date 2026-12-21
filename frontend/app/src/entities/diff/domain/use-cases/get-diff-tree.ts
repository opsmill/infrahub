import type { PaginationParams } from "@/shared/api/types";

import { mapDiffMetadata } from "@/entities/diff/api/diff-metadata.mappers";
import {
  type DiffTreeFilters,
  getDiffTreeFromApi,
} from "@/entities/diff/api/get-diff-tree-from-api";

import type { DiffTreeNode } from "../model/diff-metadata";

export const DIFF_TREE_PER_PAGE = 300;

export type GetDiffTreeInfiniteQueryOptionsParams = {
  branchName: string;
  filters?: DiffTreeFilters;
  proposedChangeId?: string;
};

export interface GetDiffTreeParams
  extends PaginationParams,
    GetDiffTreeInfiniteQueryOptionsParams {}

export const getDiffTree = async ({
  branchName,
  limit = DIFF_TREE_PER_PAGE,
  offset,
  filters,
  proposedChangeId,
}: GetDiffTreeParams) => {
  const { data } = await getDiffTreeFromApi({
    branchName,
    limit,
    offset,
    filters,
    proposedChangeId,
  });

  const tree = data.DiffTree;
  if (!tree) return tree;
  return {
    ...tree,
    nodes: tree.nodes?.map((node): DiffTreeNode => ({ ...node, ...mapDiffMetadata(node) })) ?? [],
  };
};
