import { describe, expect, test } from "vitest";

import { BranchStatus } from "@/shared/api/graphql/generated/types";

import { getPermission } from "@/entities/permission/domain/rules/get-permission";

import {
  type CanRunCheckDefinitionsParams,
  canRunCheckDefinitions,
} from "./can-run-check-definitions";

const ALLOWED = { isAllowed: true };
const DENIED_CREATE = {
  isAllowed: false,
  message: "You don't have permission to create this object.",
};
const DENIED_UPDATE = {
  isAllowed: false,
  message: "You don't have permission to update this object.",
};

const allowedOnBranch: CanRunCheckDefinitionsParams = {
  isAuthenticated: true,
  create: ALLOWED,
  update: ALLOWED,
  isDefaultBranch: false,
  hasEditDefaultBranch: undefined,
};

const mergedBranchPermission = getPermission([], {
  branch: { status: BranchStatus.MERGED },
});
const failedRequestPermission = getPermission(undefined);

describe("canRunCheckDefinitions", () => {
  test.each<{ case: string; params: CanRunCheckDefinitionsParams; message: string }>([
    {
      case: "signed out",
      params: { ...allowedOnBranch, isAuthenticated: false },
      message: "Sign in to run checks",
    },
    {
      case: "create denied",
      params: { ...allowedOnBranch, create: DENIED_CREATE },
      message: DENIED_CREATE.message,
    },
    {
      case: "update denied",
      params: { ...allowedOnBranch, update: DENIED_UPDATE },
      message: DENIED_UPDATE.message,
    },
    {
      case: "create not loaded yet",
      params: { ...allowedOnBranch, create: undefined },
      message: "Loading permissions...",
    },
    {
      case: "update not loaded yet",
      params: { ...allowedOnBranch, update: undefined },
      message: "Loading permissions...",
    },
    {
      case: "default branch without the permission to edit it",
      params: { ...allowedOnBranch, isDefaultBranch: true, hasEditDefaultBranch: false },
      message: "You need permission to edit the default branch to run checks on it",
    },
    {
      case: "default branch while the permission to edit it is loading",
      params: { ...allowedOnBranch, isDefaultBranch: true, hasEditDefaultBranch: undefined },
      message: "Loading permissions...",
    },
    {
      case: "merged branch",
      params: {
        ...allowedOnBranch,
        create: mergedBranchPermission.create,
        update: mergedBranchPermission.update,
      },
      message: "Cannot edit objects on a merged branch",
    },
  ])("denied: $case", ({ params, message }) => {
    // WHEN
    const result = canRunCheckDefinitions(params);

    // THEN
    expect(result).toEqual({ isAllowed: false, message });
  });

  test("checks the sign-in before the permissions", () => {
    // WHEN
    const result = canRunCheckDefinitions({
      ...allowedOnBranch,
      isAuthenticated: false,
      create: DENIED_CREATE,
    });

    // THEN
    expect(result).toEqual({ isAllowed: false, message: "Sign in to run checks" });
  });

  test("allowed: a failed permission request, which the backend then decides", () => {
    // WHEN
    const result = canRunCheckDefinitions({
      ...allowedOnBranch,
      create: failedRequestPermission.create,
      update: failedRequestPermission.update,
    });

    // THEN
    expect(result).toEqual({ isAllowed: true });
  });

  test("allowed: create and update on a branch other than the default", () => {
    // WHEN
    const result = canRunCheckDefinitions(allowedOnBranch);

    // THEN
    expect(result).toEqual({ isAllowed: true });
  });

  test("allowed: the default branch with the permission to edit it", () => {
    // WHEN
    const result = canRunCheckDefinitions({
      ...allowedOnBranch,
      isDefaultBranch: true,
      hasEditDefaultBranch: true,
    });

    // THEN
    expect(result).toEqual({ isAllowed: true });
  });
});
