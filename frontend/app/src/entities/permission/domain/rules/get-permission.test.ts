import { describe, expect, test } from "vitest";

import { BranchStatus } from "@/shared/api/graphql/generated/types";

import type { PermissionData } from "../model/permission";
import { PERMISSION_ALLOW_ALL } from "../model/permission";
import { getPermission } from "./get-permission";

const createPermissionNode = (overrides?: Partial<PermissionData>): { node: PermissionData } => ({
  node: {
    kind: "TestKind",
    view: "ALLOW",
    create: "ALLOW",
    update: "ALLOW",
    delete: "ALLOW",
    ...overrides,
  },
});

describe("getPermission", () => {
  describe("without branch options", () => {
    test("returns PERMISSION_ALLOW_ALL when no permission data", () => {
      const result = getPermission();

      expect(result).toEqual(PERMISSION_ALLOW_ALL);
    });

    test("returns PERMISSION_ALLOW_ALL when undefined", () => {
      const result = getPermission(undefined);

      expect(result).toEqual(PERMISSION_ALLOW_ALL);
    });

    test("returns allowed for all actions when all ALLOW", () => {
      const result = getPermission([createPermissionNode()]);

      expect(result.view.isAllowed).toBe(true);
      expect(result.create.isAllowed).toBe(true);
      expect(result.update.isAllowed).toBe(true);
      expect(result.delete.isAllowed).toBe(true);
    });

    test("returns denied with message for DENY actions", () => {
      const result = getPermission([createPermissionNode({ create: "DENY", delete: "DENY" })]);

      expect(result.view.isAllowed).toBe(true);
      expect(result.create.isAllowed).toBe(false);
      expect(result.update.isAllowed).toBe(true);
      expect(result.delete.isAllowed).toBe(false);
    });

    test("returns allowed if any permission node has ALLOW", () => {
      const result = getPermission([
        createPermissionNode({ update: "DENY" }),
        createPermissionNode({ update: "ALLOW" }),
      ]);

      expect(result.update.isAllowed).toBe(true);
    });
  });

  describe("with branch OPEN", () => {
    test("does not override permissions when branch is OPEN", () => {
      const result = getPermission([createPermissionNode()], {
        branch: { status: BranchStatus.OPEN },
      });

      expect(result.view.isAllowed).toBe(true);
      expect(result.create.isAllowed).toBe(true);
      expect(result.update.isAllowed).toBe(true);
      expect(result.delete.isAllowed).toBe(true);
    });

    test("does not override PERMISSION_ALLOW_ALL when branch is OPEN", () => {
      const result = getPermission(undefined, {
        branch: { status: BranchStatus.OPEN },
      });

      expect(result).toEqual(PERMISSION_ALLOW_ALL);
    });
  });

  describe("with branch MERGED", () => {
    test.each([
      { scenario: "no permission data", permissions: undefined, view: true },
      { scenario: "explicit grants", permissions: [createPermissionNode()], view: true },
      {
        scenario: "a denied view",
        permissions: [createPermissionNode({ view: "DENY" })],
        view: false,
      },
    ])("preserves view and denies every write with $scenario", ({ permissions, view }) => {
      const result = getPermission(permissions, { branch: { status: BranchStatus.MERGED } });
      expect(result.view.isAllowed).toBe(view);
      for (const action of ["create", "update", "delete"] as const) {
        expect(result[action]).toEqual({
          isAllowed: false,
          message: "Cannot edit objects on a merged branch",
        });
      }
    });
  });

  describe("getMessage", () => {
    test("returns DENY message", () => {
      const result = getPermission([createPermissionNode({ create: "DENY" })]);

      expect(result.create.isAllowed).toBe(false);
      expect(result.create).toHaveProperty(
        "message",
        "You don't have permission to create this object."
      );
    });

    test("returns ALLOW_DEFAULT message", () => {
      const result = getPermission([createPermissionNode({ update: "ALLOW_DEFAULT" })]);

      expect(result.update.isAllowed).toBe(false);
      expect(result.update).toHaveProperty(
        "message",
        "This action is only allowed on the default branch. Please switch to the default branch to update this object."
      );
    });

    test("returns ALLOW_OTHER message", () => {
      const result = getPermission([createPermissionNode({ delete: "ALLOW_OTHER" })]);

      expect(result.delete.isAllowed).toBe(false);
      expect(result.delete).toHaveProperty(
        "message",
        "This action is not allowed on the default branch. Please switch to a different branch to delete this object."
      );
    });
  });

  describe("reason", () => {
    test.each(["DENY", "ALLOW_DEFAULT", "ALLOW_OTHER"] as const)(
      "keeps the %s decision as the reason of a denial",
      (decision) => {
        const result = getPermission([createPermissionNode({ create: decision })]);

        expect(result.create).toHaveProperty("reason", decision);
      }
    );

    test("gives no reason on a merged branch", () => {
      const result = getPermission([createPermissionNode({ create: "DENY" })], {
        branch: { status: BranchStatus.MERGED },
      });

      expect(result.create).not.toHaveProperty("reason");
    });
  });

  describe("with the decisions of one node", () => {
    test("keeps the kind decisions and adds the decisions Infrahub returns for the node", () => {
      const result = getPermission([createPermissionNode()], {
        node: {
          update: "DENY",
          hand_over: "ALLOW",
          delete: "ALLOW_OTHER",
          fields: [
            { field: "member_of_groups", update: "ALLOW" },
            { field: "profiles", update: "ALLOW_DEFAULT" },
          ],
        },
      });

      expect(result.update).toEqual({ isAllowed: true });
      expect(result.node).toEqual({
        handOver: { isAllowed: true },
        update: { isAllowed: false, message: "You don't have permission to update this object." },
        delete: {
          isAllowed: false,
          message:
            "This action is not allowed on the default branch. Please switch to a different branch to delete this object.",
        },
        fields: {
          member_of_groups: { isAllowed: true },
          profiles: {
            isAllowed: false,
            message:
              "This action is only allowed on the default branch. Please switch to the default branch to update this object.",
          },
        },
      });
    });

    test("has no node decisions when Infrahub returns none for the node", () => {
      const result = getPermission([createPermissionNode()], { node: null });

      expect(result).not.toHaveProperty("node");
    });

    test("drops the node decisions on a merged branch so its refusal applies to every change", () => {
      const result = getPermission([createPermissionNode()], {
        branch: { status: BranchStatus.MERGED },
        node: {
          update: "ALLOW",
          delete: "ALLOW",
          hand_over: "ALLOW",
          fields: [{ field: "member_of_groups", update: "ALLOW" }],
        },
      });

      expect(result).not.toHaveProperty("node");
      expect(result.update).toHaveProperty("message", "Cannot edit objects on a merged branch");
    });
  });
});
