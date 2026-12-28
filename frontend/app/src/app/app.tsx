import { addCollection } from "@iconify-icon/react";
import mdiIcons from "@iconify-json/mdi/icons.json" with { type: "json" };
import { QueryClientProvider } from "@tanstack/react-query";
import { Provider } from "jotai";
import { NuqsAdapter } from "nuqs/adapters/react-router/v7";
import { ErrorBoundary } from "react-error-boundary";
import { RouterProvider } from "react-router";

import { TanStackQueryDevtools } from "@/app/devtools";
import { router } from "@/app/router";

import { queryClient } from "@/shared/api/rest/client";
import { ErrorBoundaryApp } from "@/shared/components/errors/error-boundary-app";
import { PendingLocationContext } from "@/shared/routing/navigation";
import { store } from "@/shared/stores";

import { AuthProvider } from "@/entities/authentication/ui/auth-provider";
import { ConfigProvider } from "@/entities/config/ui/config-provider";
import { ThemeProvider } from "@/entities/config/ui/theme-provider";
import { DatePreferencesProvider } from "@/entities/preferences/ui/date-preferences-provider";
import { DocumentTitle } from "@/entities/preferences/ui/document-title";
import { InstanceFavicon } from "@/entities/preferences/ui/instance-favicon";

import "@/app/styles/index.css";
import "react-toastify/dist/ReactToastify.css";
import "@/app/styles/toastify-overrides.css";

addCollection(mdiIcons);

const getPendingLocation = () => router.state.navigation.location;

export function App() {
  return (
    <ThemeProvider>
      <ErrorBoundary FallbackComponent={ErrorBoundaryApp}>
        <NuqsAdapter>
          <Provider store={store}>
            <QueryClientProvider client={queryClient}>
              <AuthProvider>
                <ConfigProvider>
                  <DocumentTitle />
                  <InstanceFavicon />
                  <DatePreferencesProvider>
                    <PendingLocationContext value={getPendingLocation}>
                      <RouterProvider router={router} />
                    </PendingLocationContext>
                  </DatePreferencesProvider>
                </ConfigProvider>
              </AuthProvider>
              <TanStackQueryDevtools buttonPosition="bottom-left" />
            </QueryClientProvider>
          </Provider>
        </NuqsAdapter>
      </ErrorBoundary>
    </ThemeProvider>
  );
}
