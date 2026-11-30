import { beforeEach, describe, expect, it, vi } from "vitest";

import { getObjectsForExportFromApi } from "@/entities/nodes/object/api/get-objects-for-export-from-api";
import type { ExportColumn } from "@/entities/nodes/object/domain/model/object-export";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { SORT_DIRECTION, type Sort } from "@/entities/nodes/sort/domain/model/sort";

import { type ExportObjectsParams, exportObjects } from "./export-objects";

vi.mock("@/entities/nodes/object/api/get-objects-for-export-from-api");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");

const KIND = "InfraDevice";

const PAGE_SIZE = 3;

const COLUMNS: ExportColumn[] = [
  { name: "id", source: "core" },
  { name: "name", source: "attribute", attributeKind: "Text" },
];

const buildEdge = (id: string) => ({
  node: { id, hfid: null, display_label: id, __typename: KIND, name: { value: `name-${id}` } },
});

const buildPage = (ids: string[]) => ({ data: { [KIND]: { edges: ids.map(buildEdge) } } });

const buildIds = (count: number, start = 0) =>
  Array.from({ length: count }, (_, index) => `node-${start + index}`);

const buildParams = (overrides: Partial<ExportObjectsParams> = {}): ExportObjectsParams => ({
  kind: KIND,
  columns: COLUMNS,
  filters: [],
  sort: null,
  includeMetadata: false,
  limit: PAGE_SIZE,
  branchName: "main",
  atDate: new Date("2026-11-30T14:05:00Z"),
  signal: new AbortController().signal,
  onProgress: vi.fn(),
  ...overrides,
});

describe("exportObjects", () => {
  const getObjectsCountMock = vi.mocked(getObjectsCount);
  const getObjectsForExportFromApiMock = vi.mocked(getObjectsForExportFromApi);

  const mockPages = (...pages: string[][]) => {
    for (const ids of pages) {
      getObjectsForExportFromApiMock.mockResolvedValueOnce(buildPage(ids));
    }
  };

  beforeEach(() => {
    getObjectsCountMock.mockReset();
    getObjectsForExportFromApiMock.mockReset();
  });

  describe("count", () => {
    it("refuses an export above the node limit and reads no page", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(10_001);

      // WHEN
      const result = await exportObjects(buildParams());

      // THEN
      expect(result).toEqual({ status: "refused", count: 10_001, limit: 10_000 });
      expect(getObjectsForExportFromApiMock).not.toHaveBeenCalled();
    });

    it("reads the nodes when the count equals the node limit", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(10_000);
      mockPages(["node-0"]);

      // WHEN
      const result = await exportObjects(buildParams());

      // THEN
      expect(result.status).toBe("completed");
    });

    it("returns an empty result when no node matches, and reads no page", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(0);

      // WHEN
      const result = await exportObjects(buildParams());

      // THEN
      expect(result).toEqual({ status: "empty" });
      expect(getObjectsForExportFromApiMock).not.toHaveBeenCalled();
    });
  });

  describe("pages", () => {
    it("requests the pages one page size apart, starting at offset 0", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(2 * PAGE_SIZE + 1);
      mockPages(buildIds(PAGE_SIZE), buildIds(PAGE_SIZE, PAGE_SIZE), buildIds(1, 2 * PAGE_SIZE));

      // WHEN
      await exportObjects(buildParams());

      // THEN
      expect(
        getObjectsForExportFromApiMock.mock.calls.map(([params]) => [params.offset, params.limit])
      ).toEqual([
        [0, PAGE_SIZE],
        [PAGE_SIZE, PAGE_SIZE],
        [2 * PAGE_SIZE, PAGE_SIZE],
      ]);
    });

    it("stops when it has read as many nodes as the count", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(PAGE_SIZE);
      mockPages(buildIds(PAGE_SIZE));

      // WHEN
      await exportObjects(buildParams());

      // THEN
      expect(getObjectsForExportFromApiMock).toHaveBeenCalledTimes(1);
    });

    it("stops at a page that holds fewer nodes than the page size", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(2 * PAGE_SIZE);
      mockPages(buildIds(PAGE_SIZE - 1));

      // WHEN
      await exportObjects(buildParams());

      // THEN
      expect(getObjectsForExportFromApiMock).toHaveBeenCalledTimes(1);
    });

    it("reports the progress after each page", async () => {
      // GIVEN
      const onProgress = vi.fn();
      const total = 2 * PAGE_SIZE + 1;
      getObjectsCountMock.mockResolvedValue(total);
      mockPages(buildIds(PAGE_SIZE), buildIds(PAGE_SIZE, PAGE_SIZE), buildIds(1, 2 * PAGE_SIZE));

      // WHEN
      await exportObjects(buildParams({ onProgress }));

      // THEN
      expect(onProgress.mock.calls).toEqual([
        [PAGE_SIZE, total],
        [2 * PAGE_SIZE, total],
        [total, total],
      ]);
    });

    it("returns the rows in the order the API returns the nodes", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(3);
      mockPages(["node-c", "node-a", "node-b"]);

      // WHEN
      const result = await exportObjects(buildParams());

      // THEN
      expect(result).toEqual({
        status: "completed",
        rows: [
          ["node-c", "name-node-c"],
          ["node-a", "name-node-a"],
          ["node-b", "name-node-b"],
        ],
        nodeCount: 3,
      });
    });

    it("writes the node metadata of each edge into the metadata columns", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(1);
      getObjectsForExportFromApiMock.mockResolvedValueOnce({
        data: {
          [KIND]: {
            edges: [
              {
                ...buildEdge("node-0"),
                node_metadata: {
                  created_at: "2026-11-30T15:05:00+01:00",
                  updated_at: null,
                  created_by: { display_label: "Admin" },
                  updated_by: null,
                },
              },
            ],
          },
        },
      });
      const columns: ExportColumn[] = [
        { name: "id", source: "core" },
        { name: "created_at", source: "metadata" },
        { name: "created_by", source: "metadata" },
      ];

      // WHEN
      const result = await exportObjects(buildParams({ columns, includeMetadata: true }));

      // THEN
      expect(result).toEqual({
        status: "completed",
        rows: [["node-0", "2026-11-30T14:05:00Z", "Admin"]],
        nodeCount: 1,
      });
    });
  });

  describe("arguments", () => {
    it("reads the count and every page on the same branch and at the same moment", async () => {
      // GIVEN
      const atDate = new Date("2026-11-30T14:05:00Z");
      getObjectsCountMock.mockResolvedValue(PAGE_SIZE + 1);
      mockPages(buildIds(PAGE_SIZE), buildIds(1, PAGE_SIZE));

      // WHEN
      await exportObjects(buildParams({ branchName: "feature/x", atDate }));

      // THEN
      expect(
        [...getObjectsCountMock.mock.calls, ...getObjectsForExportFromApiMock.mock.calls].map(
          ([params]) => [params.branchName, params.atDate]
        )
      ).toEqual([
        ["feature/x", atDate],
        ["feature/x", atDate],
        ["feature/x", atDate],
      ]);
    });

    it("sends the same filters to the count and the pages, without the available-rows filter", async () => {
      // GIVEN
      const nameFilter = { name: "name__value", value: "ams1" };
      const filters = [
        { name: "parent__ids", value: [{ id: "prefix-1" }] },
        nameFilter,
        { name: "include_available", value: true },
      ];
      getObjectsCountMock.mockResolvedValue(PAGE_SIZE + 1);
      mockPages(buildIds(PAGE_SIZE), buildIds(1, PAGE_SIZE));

      // WHEN
      await exportObjects(buildParams({ filters }));

      // THEN
      expect(
        [...getObjectsCountMock.mock.calls, ...getObjectsForExportFromApiMock.mock.calls].map(
          ([params]) => params.filters
        )
      ).toEqual([
        [{ name: "parent__ids", value: [{ id: "prefix-1" }] }, nameFilter],
        [{ name: "parent__ids", value: [{ id: "prefix-1" }] }, nameFilter],
        [{ name: "parent__ids", value: [{ id: "prefix-1" }] }, nameFilter],
      ]);
    });

    it("sends the list's sort, the kind and the metadata option to every page", async () => {
      // GIVEN
      const sort: Sort[] = [{ field: "name__value", direction: SORT_DIRECTION.DESC }];
      getObjectsCountMock.mockResolvedValue(PAGE_SIZE + 1);
      mockPages(buildIds(PAGE_SIZE), buildIds(1, PAGE_SIZE));

      // WHEN
      await exportObjects(buildParams({ sort, includeMetadata: true }));

      // THEN
      expect(
        getObjectsForExportFromApiMock.mock.calls.map(([params]) => [
          params.kind,
          params.sort,
          params.includeMetadata,
          params.columns,
        ])
      ).toEqual([
        [KIND, sort, true, COLUMNS],
        [KIND, sort, true, COLUMNS],
      ]);
    });

    it("sends the selected IDs to the count and to every page", async () => {
      // GIVEN
      const ids = ["node-1", "node-2", "node-3"];
      getObjectsCountMock.mockResolvedValue(PAGE_SIZE + 1);
      mockPages(buildIds(PAGE_SIZE), buildIds(1, PAGE_SIZE));

      // WHEN
      await exportObjects(buildParams({ ids }));

      // THEN
      expect(
        [...getObjectsCountMock.mock.calls, ...getObjectsForExportFromApiMock.mock.calls].map(
          ([params]) => params.ids
        )
      ).toEqual([ids, ids, ids]);
    });

    it("counts the nodes of the list's kind", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(0);

      // WHEN
      await exportObjects(buildParams({ kind: "BuiltinIPPrefix" }));

      // THEN
      expect(getObjectsCountMock).toHaveBeenCalledWith(
        expect.objectContaining({ objectKind: "BuiltinIPPrefix" })
      );
    });
  });

  describe("cancellation", () => {
    it("stops before the next page when the signal is aborted, without requesting it", async () => {
      // GIVEN
      const controller = new AbortController();
      getObjectsCountMock.mockResolvedValue(PAGE_SIZE + 1);
      getObjectsForExportFromApiMock.mockImplementationOnce(async () => {
        controller.abort();
        return buildPage(buildIds(PAGE_SIZE));
      });

      // WHEN
      const result = await exportObjects(buildParams({ signal: controller.signal }));

      // THEN
      expect(result).toEqual({ status: "cancelled" });
      expect(getObjectsForExportFromApiMock).toHaveBeenCalledTimes(1);
    });

    it("reads no page when the signal is aborted while counting", async () => {
      // GIVEN
      const controller = new AbortController();
      getObjectsCountMock.mockImplementation(async () => {
        controller.abort();
        return 1;
      });

      // WHEN
      const result = await exportObjects(buildParams({ signal: controller.signal }));

      // THEN
      expect(result).toEqual({ status: "cancelled" });
      expect(getObjectsForExportFromApiMock).not.toHaveBeenCalled();
    });

    it("returns cancelled when the signal is aborted while the last page is read", async () => {
      // GIVEN
      const controller = new AbortController();
      getObjectsCountMock.mockResolvedValue(1);
      getObjectsForExportFromApiMock.mockImplementationOnce(async () => {
        controller.abort();
        return buildPage(["node-0"]);
      });

      // WHEN
      const result = await exportObjects(buildParams({ signal: controller.signal }));

      // THEN
      expect(result).toEqual({ status: "cancelled" });
    });
  });

  describe("errors", () => {
    it("throws the error of a failed page request", async () => {
      // GIVEN
      getObjectsCountMock.mockResolvedValue(1);
      getObjectsForExportFromApiMock.mockRejectedValue(new Error("Request failed"));

      // WHEN
      const result = exportObjects(buildParams());

      // THEN
      await expect(result).rejects.toThrow("Request failed");
    });

    it("throws the error of a failed count request", async () => {
      // GIVEN
      getObjectsCountMock.mockRejectedValue(new Error("Count failed"));

      // WHEN
      const result = exportObjects(buildParams());

      // THEN
      await expect(result).rejects.toThrow("Count failed");
    });
  });
});
