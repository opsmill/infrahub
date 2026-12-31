import { Navigate } from "react-router";

import { useAppHref } from "@/shared/routing/use-app-href";

interface AppRedirectProps {
  to: string;
}

export function AppRedirect({ to }: AppRedirectProps) {
  const href = useAppHref();
  return <Navigate to={href(to)} replace />;
}
