import { describe, expect, test } from "vitest";

import { BranchStatus } from "@/shared/api/graphql/generated/types";

import type { PermissionDecision } from "@/entities/permission/domain/model/permission";
import { getPermission } from "@/entities/permission/domain/rules/get-permission";

import {
  type CanRunCheckDefinitionsParams,
  canRunCheckDefinitions,
} from "./can-run-check-definitions";

const ALLOWED: PermissionDecision = { isAllowed: true };
const DENIED_CREATE = {
  isAllowed: false,
  message: "You don't have permission to create this object.",
  reason: "DENY",
} as const;
const DENIED_UPDATE = {
  isAllowed: false,
  message: "You don't have permission to update this object.",
  reason: "DENY",
} as const;
const CREATE_ON_DEFAULT_BRANCH_ONLY = {
  isAllowed: false,
  message:
    "This action is only allowed on the default branch. Please switch to the default branch to create this object.",
  reason: "ALLOW_DEFAULT",
} as const;
const UPDATE_OFF_DEFAULT_BRANCH_ONLY = {
  isAllowed: false,
  message:
    "This action is not allowed on the default branch. Please switch to a different branch to update this object.",
  reason: "ALLOW_OTHER",
} as const;
const DENIED_WITHOUT_REASON: PermissionDecision = {
  isAllowed: false,
  message: "Permission data is missing",
};

const MISSING_CHECK_INSTANCE_PERMISSION =
  "You need permission to create and update Check Instance objects to run checks";
const BRANCH_WITHOUT_CHECK_INSTANCE_KIND =
  "Rebase this branch to bring it up to date with the default branch, then run checks.";

const allowedOnBranch: CanRunCheckDefinitionsParams = {
  isAuthenticated: true,
  hasCheckInstanceKind: true,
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
      message: MISSING_CHECK_INSTANCE_PERMISSION,
    },
    {
      case: "update denied",
      params: { ...allowedOnBranch, update: DENIED_UPDATE },
      message: MISSING_CHECK_INSTANCE_PERMISSION,
    },
    {
      case: "create allowed only on the default branch",
      params: { ...allowedOnBranch, create: CREATE_ON_DEFAULT_BRANCH_ONLY },
      message: "Switch to the default branch to run checks",
    },
    {
      case: "update allowed only on branches other than the default",
      params: { ...allowedOnBranch, update: UPDATE_OFF_DEFAULT_BRANCH_ONLY },
      message: "Switch to a branch other than the default branch to run checks",
    },
    {
      case: "denied without a reason",
      params: { ...allowedOnBranch, create: DENIED_WITHOUT_REASON },
      message: DENIED_WITHOUT_REASON.message,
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
      case: "branch schema without the Check Instance kind",
      params: {
        ...allowedOnBranch,
        hasCheckInstanceKind: false,
        create: undefined,
        update: undefined,
      },
      message: BRANCH_WITHOUT_CHECK_INSTANCE_KIND,
    },
    {
      case: "branch schema not loaded yet",
      params: { ...allowedOnBranch, hasCheckInstanceKind: undefined },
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

  test("checks the sign-in before the branch schema", () => {
    // WHEN
    const result = canRunCheckDefinitions({
      ...allowedOnBranch,
      isAuthenticated: false,
      hasCheckInstanceKind: false,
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
