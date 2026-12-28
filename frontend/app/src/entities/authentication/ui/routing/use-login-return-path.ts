import { useOptimisticSearchParams } from "nuqs/adapters/react-router/v7";
import { type Path, useLocation } from "react-router";

export function useLoginReturnPath(): Path {
  const { pathname, hash } = useLocation();
  const search = useOptimisticSearchParams().toString();
  return { pathname, hash, search: search ? `?${search}` : "" };
}
