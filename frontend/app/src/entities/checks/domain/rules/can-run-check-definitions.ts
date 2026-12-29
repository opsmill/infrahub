import type {
  PermissionDecision,
  PermissionDenialReason,
} from "@/entities/permission/domain/model/permission";

export interface CanRunCheckDefinitionsParams {
  isAuthenticated: boolean;
  hasCheckInstanceKind: boolean | undefined;
  create: PermissionDecision | undefined;
  update: PermissionDecision | undefined;
  isDefaultBranch: boolean;
  hasEditDefaultBranch: boolean | undefined;
}

export type CheckRunPermission = { isAllowed: true } | { isAllowed: false; message: string };

const SIGNED_OUT = "Sign in to run checks";
const LOADING = "Loading permissions...";
const BRANCH_WITHOUT_CHECK_INSTANCE_KIND =
  "Rebase this branch to bring it up to date with the default branch, then run checks.";
const DEFAULT_BRANCH_EDIT_DENIED =
  "You need permission to edit the default branch to run checks on it";

const DENIAL_REASON_MESSAGES: Record<PermissionDenialReason, string> = {
  DENY: "You need permission to create and update Check Instance objects to run checks",
  ALLOW_DEFAULT: "Switch to the default branch to run checks",
  ALLOW_OTHER: "Switch to a branch other than the default branch to run checks",
};

const denied = (message: string): CheckRunPermission => ({ isAllowed: false, message });

const getDenialMessage = ({
  message,
  reason,
}: Extract<PermissionDecision, { isAllowed: false }>): string => {
  if (reason) return DENIAL_REASON_MESSAGES[reason];
  return message;
};

// The backend refuses a run without create and update on check instances and, on the default
// branch, without the permission to edit it.
export const canRunCheckDefinitions = ({
  isAuthenticated,
  hasCheckInstanceKind,
  create,
  update,
  isDefaultBranch,
  hasEditDefaultBranch,
}: CanRunCheckDefinitionsParams): CheckRunPermission => {
  if (!isAuthenticated) return denied(SIGNED_OUT);
  if (hasCheckInstanceKind === undefined) return denied(LOADING);
  if (!hasCheckInstanceKind) return denied(BRANCH_WITHOUT_CHECK_INSTANCE_KIND);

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
