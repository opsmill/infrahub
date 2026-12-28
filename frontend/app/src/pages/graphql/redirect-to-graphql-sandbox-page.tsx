import { Navigate, useLocation, useParams } from "react-router";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

const RedirectToGraphqlSandboxPage = () => {
  const appHref = useAppHref();

  const { branch } = useParams();
  const location = useLocation();

  return <Navigate to={appHref("/graphql", { branch })} state={{ from: location }} replace />;
};

export function Component() {
  return <RedirectToGraphqlSandboxPage />;
}
