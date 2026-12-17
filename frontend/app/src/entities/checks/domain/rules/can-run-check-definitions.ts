import type { PermissionDenialReason } from "@/entities/permission/domain/model/permission";

interface PermissionDecisionInput {
  isAllowed: boolean;
  message?: string;
  reason?: PermissionDenialReason;
}

export interface CanRunCheckDefinitionsParams {
  isAuthenticated: boolean;
  create: PermissionDecisionInput | undefined;
  update: PermissionDecisionInput | undefined;
  isDefaultBranch: boolean;
  hasEditDefaultBranch: boolean | undefined;
}

export type CheckRunPermission = { isAllowed: true } | { isAllowed: false; message: string };

const SIGNED_OUT = "Sign in to run checks";
const LOADING = "Loading permissions...";
const DENIED = "You don't have permission to run checks";
const DEFAULT_BRANCH_EDIT_DENIED =
  "You need permission to edit the default branch to run checks on it";

const DENIAL_REASON_MESSAGES: Record<PermissionDenialReason, string> = {
  DENY: "You need permission to create and update Check Instance objects to run checks",
  ALLOW_DEFAULT: "Switch to the default branch to run checks",
  ALLOW_OTHER: "Switch to a branch other than the default branch to run checks",
};

const denied = (message: string): CheckRunPermission => ({ isAllowed: false, message });

const getDenialMessage = ({ message, reason }: PermissionDecisionInput): string => {
  if (reason) return DENIAL_REASON_MESSAGES[reason];
  return message ?? DENIED;
};

// Mirrors the backend, which needs create and update on check instances and, on the default branch,
// the permission to edit it.
export const canRunCheckDefinitions = ({
  isAuthenticated,
  create,
  update,
  isDefaultBranch,
  hasEditDefaultBranch,
}: CanRunCheckDefinitionsParams): CheckRunPermission => {
  if (!isAuthenticated) return denied(SIGNED_OUT);

  for (const decision of [create, update]) {
    if (!decision) return denied(LOADING);
    if (!decision.isAllowed) return denied(getDenialMessage(decision));
  }

  if (isDefaultBranch) {
    if (hasEditDefaultBranch === undefined) return denied(LOADING);
    if (!hasEditDefaultBranch) return denied(DEFAULT_BRANCH_EDIT_DENIED);
  }

  return { isAllowed: true };
};
