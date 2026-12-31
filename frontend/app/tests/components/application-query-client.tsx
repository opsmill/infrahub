import { QueryClientProvider } from "@tanstack/react-query";
import type React from "react";
import { vi } from "vitest";

import { queryClient } from "../../src/shared/api/rest/client";
import { renderOnWorkingBranch } from "./render";

/**
 * Opens a page on the query client of the application, whose cache outlives the page and which marks every query as
 * stale after a mutation. The client that a test creates by default does neither.
 */
export const openPage = (page: React.ReactElement) =>
  renderOnWorkingBranch(<QueryClientProvider client={queryClient}>{page}</QueryClientProvider>);

/** Moves the clock that decides whether cached data is stale. Timers and requests keep running in real time. */
export const passTime = (seconds: number) => vi.setSystemTime(Date.now() + seconds * 1000);

export const useMovableClock = () =>
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2027-01-04T10:00:00Z") });

export function createPendingResponse<T>() {
  let respondWith: (value: T) => void = () => {};
  const response = new Promise<T>((resolve) => {
    respondWith = resolve;
  });
  return { response, respondWith: (value: T) => respondWith(value) };
}
