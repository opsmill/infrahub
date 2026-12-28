import { createStore, Provider } from "jotai";
import type React from "react";
import { renderHook } from "vitest-browser-react";

import { BranchContext } from "../../src/entities/branches/ui/branches-provider";
import { TimeFrameContext } from "../../src/entities/navigation/ui/routing/time-frame-provider";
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
        <BranchContext value={{ currentBranch, setCurrentBranch: () => {} }}>
          <TimeFrameContext value={at ?? null}>{children}</TimeFrameContext>
        </BranchContext>
      </Provider>
    ),
  });
  return result.current;
}
