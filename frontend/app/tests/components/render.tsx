import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Provider } from "jotai";
import { NuqsAdapter } from "nuqs/adapters/react-router/v7";
import type React from "react";
import { BrowserRouter } from "react-router";
import { render as renderFromVitest } from "vitest-browser-react";

import { AppToastContainer } from "../../src/app/app-toast-container";
import { CurrentBranchProvider } from "../../src/entities/branches/ui/current-branch-provider";
import { SourceBranchesProvider } from "../../src/entities/branches/ui/queries/source-branch.query";
import { ConfigContext } from "../../src/entities/config/ui/config-provider";
import { IpamUrlProvider } from "../../src/entities/ipam/ip-namespaces/ui/routing/ipam-urls";
import { DEFAULT_QUERY_STALE_TIME_MS } from "../../src/shared/api/query-stale-time";
import { TimeFrameProvider } from "../../src/shared/routing/time-frame-provider";
import { store } from "../../src/shared/stores";
import { generateBranch } from "../fake/branch";
import { generateConfig } from "../fake/config";

import "/src/app/styles/index.css";
import "react-toastify/dist/ReactToastify.css";

export const render = (component: React.ReactElement, options = {}) => {
  const branch = new URLSearchParams(window.location.search).get("branch");
  const currentBranch = generateBranch(branch ? { name: branch } : { is_default: true });
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        // A query with its own retry policy retries at once, so a test doesn't wait on the backoff.
        retryDelay: 0,
        staleTime: DEFAULT_QUERY_STALE_TIME_MS,
      },
    },
  });

  return renderFromVitest(component, {
    wrapper: ({ children }) => {
      return (
        <NuqsAdapter>
          <Provider store={store}>
            <QueryClientProvider client={queryClient}>
              <BrowserRouter>
                <AppToastContainer />
                <ConfigContext value={generateConfig()}>
                  <SourceBranchesProvider>
                    <CurrentBranchProvider value={{ currentBranch, setCurrentBranch: () => {} }}>
                      <TimeFrameProvider>
                        <IpamUrlProvider>{children}</IpamUrlProvider>
                      </TimeFrameProvider>
                    </CurrentBranchProvider>
                  </SourceBranchesProvider>
                </ConfigContext>
              </BrowserRouter>
            </QueryClientProvider>
          </Provider>
        </NuqsAdapter>
      );
    },
    ...options,
  });
};

export function renderOnWorkingBranch(
  component: React.ReactElement,
  currentBranch = generateBranch()
) {
  return render(
    <CurrentBranchProvider value={{ currentBranch, setCurrentBranch: () => {} }}>
      {component}
    </CurrentBranchProvider>
  );
}
