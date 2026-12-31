import { createStore, Provider } from "jotai";
import type React from "react";
import { renderHook } from "vitest-browser-react";

import { CurrentBranchProvider } from "../../src/entities/branches/ui/current-branch-provider";
import { TimeFrameContext } from "../../src/shared/routing/time-frame-provider";
import { generateBranch } from "../fake/branch";

export async function renderUrlHook<T>(
  hook: () => T,
  { branch, at }: { branch?: string; at?: Date } = {}
) {
  const currentBranch = generateBranch({ name: branch ?? "primary", is_default: !branch });
  const store = createStore();
  const { result } = await renderHook(hook, {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <Provider store={store}>
        <CurrentBranchProvider value={{ currentBranch, setCurrentBranch: () => {} }}>
          <TimeFrameContext value={at ? { date: at, value: at.toISOString() } : null}>
            {children}
          </TimeFrameContext>
        </CurrentBranchProvider>
      </Provider>
    ),
  });
  return result.current;
}
