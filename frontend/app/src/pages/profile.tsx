import { Navigate } from "react-router";

import { useAppHref } from "@/shared/routing/use-app-href";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { UserProfilePage } from "@/entities/user-profile/ui/user-profile";

export function Component() {
  const appHref = useAppHref();

  const auth = useAuth();

  if (!auth.isAuthenticated) {
    return <Navigate replace to={appHref("/")} />;
  }

  return <UserProfilePage />;
}
