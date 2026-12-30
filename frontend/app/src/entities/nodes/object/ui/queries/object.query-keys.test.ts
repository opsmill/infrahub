import { hashKey } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import type { Sort } from "@/entities/nodes/sort/domain/model/sort";

describe("objectQueryKeys", () => {
  it("returns base query key for all", () => {
    // WHEN
    const result = objectQueryKeys.all;

    // THEN
    expect(result).toEqual(["objects"]);
  });

  it("returns query key for allWithContext", () => {
    // GIVEN
    const contextParams = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
    };

    // WHEN
    const result = objectQueryKeys.allWithContext(contextParams);

    // THEN
    expect(result).toEqual(["objects", "branchName", contextParams.atDate]);
  });

  it("returns query key for lists", () => {
    // GIVEN
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "RandomKind",
    };

    // WHEN
    const result = objectQueryKeys.lists(params);

    // THEN
    expect(result).toEqual(["objects", "branchName", params.atDate, "RandomKind"]);
  });

  describe("list", () => {
    const filters: Filter[] = [{ name: "include_available", value: "true" }];
    const sort: Sort[] = [{ field: "name__value", direction: "ASC" }];
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "RandomKind",
      filters,
      sort,
      request: { attributes: ["name", "status"], relationships: ["tags"] },
    };

    it("includes the filters, the sort and what the list requests", () => {
      // WHEN
      const result = objectQueryKeys.list(params);

      // THEN
      expect(result).toEqual([
        "objects",
        "branchName",
        params.atDate,
        "RandomKind",
        "list",
        {
          filters,
          sort,
          request: { attributes: ["name", "status"], relationships: ["tags"] },
        },
      ]);
    });

    it.each([
      ["another attribute", { attributes: ["name"], relationships: ["tags"] }],
      ["another relationship", { attributes: ["name", "status"], relationships: [] }],
      ["the metadata of each field", { ...params.request, options: { withMetadata: true } }],
      ["another GraphQL query", { ...params.request, name: "ip-addresses" }],
    ])("differs between two lists when one requests %s", (_, request) => {
      expect(hashKey(objectQueryKeys.list({ ...params, request }))).not.toBe(
        hashKey(objectQueryKeys.list(params))
      );
    });
  });

  it("returns query key for count without sort, since sort never changes the row count", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "include_available", value: "true" }];
    const sort: Sort[] = [{ field: "name__value", direction: "ASC" }];
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "RandomKind",
      filters,
      sort,
    };

    // WHEN
    const result = objectQueryKeys.count(params);

    // THEN
    expect(result).toEqual([
      "objects",
      "branchName",
      params.atDate,
      "RandomKind",
      "count",
      filters,
    ]);
  });

  it("returns a query key for the target lineage under the node, on its branch and date", () => {
    // GIVEN
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "ProfileInfraDevice",
      objectId: "profile-1",
    };

    // WHEN
    const result = objectQueryKeys.targetLineageMetadata(params);

    // THEN
    expect(result).toEqual([
      "objects",
      "branchName",
      params.atDate,
      "ProfileInfraDevice",
      "profile-1",
      "target-lineage",
    ]);
  });

  it("returns a query key for the lineage of a relationship under the node, on its branch and date", () => {
    // GIVEN
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "InfraDevice",
      objectId: "device-1",
      relationshipName: "interfaces",
    };

    // WHEN
    const result = objectQueryKeys.relationshipLineageMetadata(params);

    // THEN
    expect(result).toEqual([
      "objects",
      "branchName",
      params.atDate,
      "InfraDevice",
      "device-1",
      "interfaces",
      "lineage",
    ]);
  });

  it("returns query key for detail", () => {
    // GIVEN
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "RandomKind",
      objectId: "123",
    };

    // WHEN
    const result = objectQueryKeys.detail(params);

    // THEN
    expect(result).toEqual(["objects", "branchName", params.atDate, "RandomKind", "123"]);
  });

  it("returns query key for ancestors", () => {
    // GIVEN
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "RandomKind",
      objectId: "123",
    };

    // WHEN
    const result = objectQueryKeys.ancestors(params);

    // THEN
    expect(result).toEqual([
      "objects",
      "branchName",
      params.atDate,
      "RandomKind",
      "123",
      "ancestors",
    ]);
  });
});
