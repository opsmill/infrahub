import { Outlet } from "react-router";

import { IpamUrlProvider } from "@/entities/ipam/ip-namespaces/ui/routing/ipam-urls";
import { LicenseBanner } from "@/entities/license/ui/license-banner";
import { AppHeader } from "@/entities/navigation/ui/app-header";
import { AppSidebar } from "@/entities/navigation/ui/sidebar/app-sidebar";
import { InstanceColorBar } from "@/entities/preferences/ui/instance-color-bar";
import { StagedSchemaChangeBanner } from "@/entities/schema-changes/ui/staged-schema-change-banner";

function AppLayout() {
  return (
    <IpamUrlProvider>
      <div className="flex h-screen w-screen flex-col bg-background text-foreground">
        <InstanceColorBar />

        <div className="flex min-h-0 flex-1 flex-col p-0.5">
          <div className="flex min-h-0 w-full flex-1 gap-0.5">
            <AppSidebar />

            <div className="flex h-full grow flex-col gap-0.5 overflow-hidden">
              <LicenseBanner />

              <AppHeader />

              <StagedSchemaChangeBanner />

              <Outlet />
            </div>
          </div>
        </div>
      </div>
    </IpamUrlProvider>
  );
}

export const Component = AppLayout;
