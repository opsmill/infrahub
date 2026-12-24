import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { runCheck } from "@/entities/diff/domain/use-cases/run-check";
import {
  useLastRunAcceptedAt,
  useRunCheckMutation,
} from "@/entities/diff/ui/queries/run-check.mutation";

vi.mock("@/entities/diff/domain/use-cases/run-check");

const PROPOSED_CHANGE_ID = "proposed-change-1";

describe("useLastRunAcceptedAt", () => {
  test("starts the wait for a run when the backend accepts it, not when the request is sent", async () => {
    // GIVEN
    let accept = () => {};
    vi.mocked(runCheck).mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          accept = resolve;
        })
    );
    const queryClient = new QueryClient();
    const wrapper = ({ children }: { children: React.ReactNode }) =>
      React.createElement(QueryClientProvider, { client: queryClient }, children);
    const { result } = await renderHook(
      () => ({
        mutation: useRunCheckMutation(),
        acceptedAt: useLastRunAcceptedAt(PROPOSED_CHANGE_ID),
      }),
      { wrapper }
    );
    const request = result.current.mutation.mutateAsync({
      proposedChangeId: PROPOSED_CHANGE_ID,
      checkType: "ALL",
    });
    await new Promise((resolve) => setTimeout(resolve, 50));
    const acceptanceStart = Date.now();

    // WHEN
    accept();
    await request;

    // THEN
    await expect.poll(() => result.current.acceptedAt).toBeGreaterThanOrEqual(acceptanceStart);
  });
});
