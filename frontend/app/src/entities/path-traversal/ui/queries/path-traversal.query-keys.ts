import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import type {
  GetPathTraversalParams,
  GetReachableNodesParams,
} from "@/entities/path-traversal/domain/model/path-traversal";

export const pathTraversalQueryKeys = {
  all: [...objectQueryKeys.all, "path-traversal"] as const,
  traverse: (params: GetPathTraversalParams) =>
    [...pathTraversalQueryKeys.all, "traverse", params] as const,
  reachable: (params: GetReachableNodesParams) =>
    [...pathTraversalQueryKeys.all, "reachable", params] as const,
} as const;
