import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import type React from "react";
import { expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { useRefreshUntilStarted } from "./use-refresh-until-started";

test("keeps a slow read in flight across polling ticks until it records the start", async ({
  onTestFinished,
}) => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  onTestFinished(() => {
    vi.useRealTimers();
  });
  const client = new QueryClient();
  const queryKey = ["calculation"];
  const intervalMs = 100;
  let finish!: (value: string) => void;
  const response = new Promise<string>((resolve) => {
    finish = resolve;
  });
  const read = vi.fn(() => response);
  const { result } = await renderHook(
    () => {
      const { data } = useQuery({
        queryKey,
        queryFn: read,
        initialData: "previous",
        staleTime: Infinity,
      });
      return useRefreshUntilStarted({ mark: data, queryKey, intervalMs, timeoutMs: 10_000 });
    },
    {
      wrapper: ({ children }: { children: React.ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    }
  );

  result.current.waitForStart();
  await expect.poll(() => result.current.isWaiting).toBe(true);
  await vi.advanceTimersByTimeAsync(intervalMs * 2);
  expect(read).toHaveBeenCalledTimes(1);
  finish("started");

  await expect.poll(() => result.current.isWaiting).toBe(false);
  expect(client.getQueryData(queryKey)).toBe("started");
});
