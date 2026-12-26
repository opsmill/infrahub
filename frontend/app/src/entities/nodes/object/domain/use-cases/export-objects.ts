import { AVAILABLE_IP_FILTER_NAME } from "@/entities/ipam/ip-availability/domain/model/ip-availability-filter";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { getObjectsForExportFromApi } from "@/entities/nodes/object/api/get-objects-for-export-from-api";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import {
  EXPORT_NODE_LIMIT,
  type ExportColumn,
} from "@/entities/nodes/object/domain/model/object-export";
import { getExportCellValue } from "@/entities/nodes/object/domain/rules/get-export-cell-value";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import type { Sort } from "@/entities/nodes/sort/domain/model/sort";

export type ExportObjectsParams = {
  kind: string;
  columns: ExportColumn[];
  filters: Filter[];
  sort: Sort[] | null;
  ids?: string[];
  includeMetadata: boolean;
  limit: number;
  branchName: string;
  atDate: Date;
  signal: AbortSignal;
  onProgress: (read: number, total: number) => void;
};

export type ExportObjectsResult =
  | { status: "completed"; rows: string[][]; nodeCount: number }
  | { status: "refused"; count: number; limit: number }
  | { status: "empty" }
  | { status: "cancelled" };

type ExportEdge = {
  node: NodeObject;
  metadata: Record<string, unknown> | null;
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const isNodeObject = (value: unknown): value is NodeObject =>
  isRecord(value) && typeof value.id === "string" && typeof value.__typename === "string";

const toExportEdges = (edges: unknown[]): ExportEdge[] =>
  edges.flatMap((edge) => {
    if (!isRecord(edge) || !isNodeObject(edge.node)) {
      return [];
    }

    return [
      { node: edge.node, metadata: isRecord(edge.node_metadata) ? edge.node_metadata : null },
    ];
  });

const getPageEdges = (data: unknown, kind: string): ExportEdge[] => {
  const page = isRecord(data) ? data[kind] : null;

  if (!isRecord(page) || !Array.isArray(page.edges)) {
    return [];
  }

  return toExportEdges(page.edges);
};

export const exportObjects = async ({
  kind,
  columns,
  filters,
  sort,
  ids,
  includeMetadata,
  limit,
  branchName,
  atDate,
  signal,
  onProgress,
}: ExportObjectsParams): Promise<ExportObjectsResult> => {
  // With this filter, IP prefix and address lists also return available ranges, which are not nodes.
  const exportFilters = filters.filter((filter) => filter.name !== AVAILABLE_IP_FILTER_NAME);

  const count = await getObjectsCount({
    objectKind: kind,
    filters: exportFilters,
    ids,
    branchName,
    atDate,
  });

  if (count > EXPORT_NODE_LIMIT) {
    return { status: "refused", count, limit: EXPORT_NODE_LIMIT };
  }

  if (count === 0) {
    return { status: "empty" };
  }

  const rows: string[][] = [];

  for (let offset = 0; offset < count; offset += limit) {
    if (signal.aborted) {
      return { status: "cancelled" };
    }

    const { data } = await getObjectsForExportFromApi({
      kind,
      columns,
      filters: exportFilters,
      sort,
      ids,
      includeMetadata,
      limit,
      offset,
      branchName,
      atDate,
    });

    const edges = getPageEdges(data, kind);
    for (const { node, metadata } of edges) {
      rows.push(columns.map((column) => getExportCellValue(node, metadata, column)));
    }

    onProgress(rows.length, count);

    if (edges.length < limit) {
      break;
    }
  }

  if (signal.aborted) {
    return { status: "cancelled" };
  }

  return { status: "completed", rows, nodeCount: rows.length };
};
