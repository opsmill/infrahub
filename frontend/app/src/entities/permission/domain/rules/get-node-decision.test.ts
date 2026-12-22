import { describe, expect, test } from "vitest";

import { generatePermission } from "../../../../../tests/fake/permission";
import { getNodeDecision } from "./get-node-decision";

describe("getNodeDecision", () => {
  test("uses the decision of the node when Infrahub returned one", () => {
    const permission = {
      ...generatePermission(),
      node: {
        update: { isAllowed: false, message: "Not your node" },
        delete: { isAllowed: true },
        handOver: { isAllowed: true },
        fields: {},
      },
    } as const;

    expect(getNodeDecision({ permission, action: "update" })).toEqual({
      isAllowed: false,
      message: "Not your node",
    });
    expect(getNodeDecision({ permission, action: "delete" })).toEqual({ isAllowed: true });
  });

  test("uses the decision of the kind when there are no node decisions", () => {
    const permission = generatePermission({ delete: false });

    expect(getNodeDecision({ permission, action: "update" })).toEqual({ isAllowed: true });
    expect(getNodeDecision({ permission, action: "delete" })).toEqual({
      isAllowed: false,
      message: "Delete not allowed",
    });
  });
});
