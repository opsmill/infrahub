import { useOptimisticSearchParams } from "nuqs/adapters/react-router/v7";
import React from "react";
import { type Path, useLocation } from "react-router";

import { mergeSearch } from "@/shared/routing/build-href";
import { SelectionNavigationContext } from "@/shared/routing/navigation";

export function useLoginReturnPath(): Path {
  const { pathname, hash } = useLocation();
  const search = useOptimisticSearchParams().toString();
  const navigation = React.use(SelectionNavigationContext);
  return { pathname, hash, search: mergeSearch(search, {}, navigation?.edits) };
}
