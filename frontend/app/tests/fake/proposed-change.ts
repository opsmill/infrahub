import type { ProposedChangeDetail } from "@/entities/proposed-changes/domain/model/proposed-change";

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
