import { hashKey } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { relationshipsQueryKeys } from "@/entities/nodes/relationships/ui/queries/relationships.query-keys";

describe("relationshipsQueryKeys", () => {
  it("returns query key for lists", () => {
    // GIVEN
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "RandomKind",
      objectId: "123",
      relationshipName: "relName",
    };

    // WHEN
    const result = relationshipsQueryKeys.lists(params);

    // THEN
    expect(result).toEqual([
      "objects",
      "branchName",
      params.atDate,
      "RandomKind",
      "123",
      "relName",
    ]);
  });

  it("returns query key for list", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "include_available", value: "true" }];
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "RandomKind",
      objectId: "123",
      relationshipName: "relName",
      filters,
      request: { kind: "InfraInterface", attributes: ["name"], relationships: [] },
    };

    // WHEN
    const result = relationshipsQueryKeys.list(params);

    // THEN
    expect(result).toEqual([
      "objects",
      "branchName",
      params.atDate,
      "RandomKind",
      "123",
      "relName",
      { filters, request: params.request },
    ]);
  });

  it("returns query key for count", () => {
    // GIVEN
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "RandomKind",
      objectId: "123",
      relationshipName: "relName",
    };

    // WHEN
    const result = relationshipsQueryKeys.count(params);

    // THEN
    expect(result).toEqual([
      "objects",
      "branchName",
      params.atDate,
      "RandomKind",
      "123",
      "relName",
      "count",
      { queryFilter: undefined },
    ]);
  });

  it("differs between the count of an object and the count of the objects that point to it", () => {
    // GIVEN
    const params = {
      branchName: "main",
      atDate: null,
      objectKind: "CoreRepositoryGroup",
      objectId: "123",
      relationshipName: "members",
    };

    // WHEN
    const ofGroup = relationshipsQueryKeys.count(params);
    const ofRepository = relationshipsQueryKeys.count({
      ...params,
      queryFilter: "repository__ids",
    });

    // THEN
    expect(hashKey(ofGroup)).not.toBe(hashKey(ofRepository));
  });

  it("returns query key for properties", () => {
    // GIVEN
    const params = {
      branchName: "branchName",
      atDate: new Date("2024-01-01"),
      objectKind: "RandomKind",
      objectId: "123",
      relationshipName: "relName",
      relationshipId: "456",
    };

    // WHEN
    const result = relationshipsQueryKeys.properties(params);

    // THEN
    expect(result).toEqual([
      "objects",
      "branchName",
      params.atDate,
      "RandomKind",
      "123",
      "relName",
      "456",
      "properties",
    ]);
  });
});
