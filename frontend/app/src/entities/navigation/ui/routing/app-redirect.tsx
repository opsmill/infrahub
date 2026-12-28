import { Navigate } from "react-router";

import { useAppHref } from "@/shared/routing/use-app-href";

export function AppRedirect({ to }: { to: string }) {
  const href = useAppHref();
  return <Navigate to={href(to)} replace />;
}
