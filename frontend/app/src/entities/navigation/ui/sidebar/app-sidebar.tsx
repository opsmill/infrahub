import { Link } from "react-router";

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarProvider,
  SidebarTrigger,
} from "@/shared/components/layout/sidebar";
import { InfrahubLogo } from "@/shared/components/ui/infrahub-logo";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { SidebarMenu } from "@/entities/navigation/ui/sidebar/sidebar-menu";
import { SearchAnywhere } from "@/entities/search/ui/search-anywhere/search-anywhere";
import { AccountMenu } from "@/entities/user-profile/ui/account-menu";

export function AppSidebar() {
  return (
    <SidebarProvider>
      <Sidebar data-testid="sidebar" className="divide-y">
        <SidebarHeader>
          <AppSidebarHeader />
          <SearchAnywhere />
        </SidebarHeader>

        <SidebarContent>
          <SidebarMenu />
        </SidebarContent>

        <SidebarFooter className="p-1.5">
          <AccountMenu />
        </SidebarFooter>
      </Sidebar>
    </SidebarProvider>
  );
}

function AppSidebarHeader() {
  const href = useAppHref();
  return (
    // biome-ignore lint/nursery/noTailwindArbitraryValue: no-utility: a transition property list is not a design value; the timing (duration-200 ease-linear) is already tokenised
    <div className="relative h-8 transition-[height] duration-200 ease-linear group-data-[state=collapsed]:h-17.5">
      <Link
        to={href("/")}
        aria-label="Infrahub home"
        className={classNames(
          focusVisibleStyle,
          "absolute bottom-0 left-1.75 -m-1 max-w-40 overflow-hidden rounded-md border border-transparent p-0.75",
          "transition-all duration-200 ease-linear",
          "group-data-[state=collapsed]:max-w-8.25"
        )}
      >
        <InfrahubLogo aria-hidden className="h-8 max-w-none" />
      </Link>

      {/* biome-ignore lint/nursery/noTailwindArbitraryValue: no-utility: a transition property list is not a design value; the timing is already tokenised */}
      <SidebarTrigger className="absolute top-0 right-0 transition-[right] duration-200 ease-linear group-data-[state=collapsed]:right-0.75" />
    </div>
  );
}
