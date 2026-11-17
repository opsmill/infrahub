import type { ActionAvailability } from "@/shared/api/graphql/generated/types";

import type { ProposedChangeDetail } from "@/entities/proposed-changes/domain/model/proposed-change";
import type { PcActionsContextType } from "@/entities/proposed-changes/ui/pc-actions-permissions-context";

type ProposedChangeActionKey = keyof PcActionsContextType;

const ACTION_NAMES: Record<ProposedChangeActionKey, string> = {
  approve: "approve",
  cancelApprove: "cancel-approve",
  close: "close",
  merge: "merge",
  reject: "reject",
  cancelReject: "cancel-reject",
  setDraft: "set-draft",
  unsetDraft: "unset-draft",
};

export const generateProposedChange = (
  overrides?: Partial<ProposedChangeDetail>
): ProposedChangeDetail => {
  return {
    id: "1810645c-8a2b-4c3d-9e4f-c511d481b316",
    display_label: "test-proposed-change",
    __typename: "CoreProposedChange",
    name: { value: "test-proposed-change" },
    description: {
      value: "test-proposed-change's description",
      updated_at: "2024-12-12T09:36:44.968848Z",
    },
    source_branch: { value: "test-branch" },
    destination_branch: { value: "test-destination" },
    state: { value: "open" },
    is_draft: { value: false },
    approved_by: { edges: [] },
    rejected_by: { edges: [] },
    reviewers: { edges: [] },
    comments: { count: 0 },
    ...overrides,
  };
};

/** Every action is available unless an override says otherwise. */
export const generateProposedChangeActions = (
  overrides: Partial<Record<ProposedChangeActionKey, Partial<ActionAvailability>>> = {}
): Record<ProposedChangeActionKey, ActionAvailability> => {
  const entry = (key: ProposedChangeActionKey): ActionAvailability => ({
    __typename: "ActionAvailability",
    action: ACTION_NAMES[key],
    available: true,
    unavailability_reason: null,
    ...overrides[key],
  });

  return {
    approve: entry("approve"),
    cancelApprove: entry("cancelApprove"),
    close: entry("close"),
    merge: entry("merge"),
    reject: entry("reject"),
    cancelReject: entry("cancelReject"),
    setDraft: entry("setDraft"),
    unsetDraft: entry("unsetDraft"),
  };
};
