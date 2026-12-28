import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Provider } from "jotai";
import { NuqsAdapter } from "nuqs/adapters/react-router/v7";
import type React from "react";
import { BrowserRouter } from "react-router";
import { Slide, ToastContainer } from "react-toastify";
import { render as renderFromVitest } from "vitest-browser-react";

import { CurrentBranchProvider } from "../../src/entities/branches/ui/current-branch-provider";
import { ConfigContext } from "../../src/entities/config/ui/config-provider";
import { IpamUrlProvider } from "../../src/entities/ipam/ip-namespaces/ui/routing/ipam-urls";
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
        staleTime: 2000,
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
                <ToastContainer
                  hideProgressBar={true}
                  transition={Slide}
                  autoClose={5000}
                  closeOnClick={false}
                  newestOnTop
                  position="bottom-right"
                />
                <ConfigContext value={generateConfig()}>
                  <CurrentBranchProvider value={{ currentBranch, setCurrentBranch: () => {} }}>
                    <TimeFrameProvider>
                      <IpamUrlProvider>{children}</IpamUrlProvider>
                    </TimeFrameProvider>
                  </CurrentBranchProvider>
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
