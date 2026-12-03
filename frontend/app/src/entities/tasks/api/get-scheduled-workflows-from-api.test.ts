import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { getScheduledWorkflowsFromApi } from "./get-scheduled-workflows-from-api";

vi.mock("@/shared/api/graphql/client", async () => ({
  graphql: (await import("gql.tada")).graphql,
  graphqlClient: { query: vi.fn() },
}));

const mockQuery = vi.mocked(graphqlClient.query);

describe("getScheduledWorkflowsFromApi", () => {
  beforeEach(() => {
    mockQuery.mockReset();
    mockQuery.mockResolvedValue({ data: { InfrahubTaskScheduledWorkflows: { edges: [] } } });
  });

  it("leaves a failure to the error toast by default", async () => {
    // GIVEN
    const options = {};

    // WHEN
    await getScheduledWorkflowsFromApi(options);

    // THEN
    expect(mockQuery.mock.lastCall?.[0].context).toBeUndefined();
  });

  it("skips the error toast when the caller renders its own error state", async () => {
    // GIVEN
    const options = { silenceErrors: true };

    // WHEN
    await getScheduledWorkflowsFromApi(options);

    // THEN
    expect(mockQuery.mock.lastCall?.[0].context?.processErrorMessage).toEqual(expect.any(Function));
  });
});
