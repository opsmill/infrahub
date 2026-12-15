import { Navigate, useLocation } from "react-router";

/** Replaces the location with another path and keeps its query parameters and hash, so an old link keeps what it selected. */
export function NavigateKeepingSearch({ to }: { to: string }) {
  const { search, hash } = useLocation();
  return <Navigate to={{ pathname: to, search, hash }} replace />;
}
