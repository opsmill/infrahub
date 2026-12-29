import { partialMatchKey } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

import { getObjectPermissionsQueryOptions } from "./get-object-permissions.query";

const params = { kind: "InfraDevice", branchName: "main", atDate: null, userId: "admin" };

describe("getObjectPermissionsQueryOptions", () => {
  it("refreshes the decisions of a node whenever the object queries are refreshed", () => {
    // WHEN
    const { queryKey } = getObjectPermissionsQueryOptions({ ...params, objectId: "device-1" });

    // THEN
    expect(partialMatchKey(queryKey, objectQueryKeys.all)).toBe(true);
  });

  it("keeps the decisions of a kind apart from the object queries", () => {
    // WHEN
    const { queryKey } = getObjectPermissionsQueryOptions(params);

    // THEN
    expect(queryKey).toEqual(["main", null, "permissions", "InfraDevice", "admin", undefined]);
  });

  it("caches the decisions of each node apart", () => {
    // WHEN
    const first = getObjectPermissionsQueryOptions({ ...params, objectId: "device-1" });
    const second = getObjectPermissionsQueryOptions({ ...params, objectId: "device-2" });

    // THEN
    expect(first.queryKey).not.toEqual(second.queryKey);
  });
});
