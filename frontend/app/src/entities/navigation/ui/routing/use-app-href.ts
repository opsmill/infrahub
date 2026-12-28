import { use } from "react";

import { QSP } from "@/shared/config/qsp";
import { buildHref } from "@/shared/routing/build-href";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { TimeFrameContext } from "@/entities/navigation/ui/routing/time-frame-provider";

export interface AppHrefOptions {
  branch?: string | null;
  at?: Date | null;
  query?: Record<string, string | null | undefined>;
}

export function useAppHref(extraDefaults?: AppHrefOptions["query"]) {
  const { currentBranch } = useCurrentBranch();
  const at = use(TimeFrameContext);
  const defaults = {
    [QSP.BRANCH]: currentBranch.is_default ? null : currentBranch.name,
    [QSP.DATETIME]: at?.toISOString(),
    ...extraDefaults,
  };

  return (path: string, options: AppHrefOptions = {}) =>
    buildHref(path, defaults, {
      ...options.query,
      [QSP.BRANCH]: options.branch,
      [QSP.DATETIME]: options.at === null ? null : options.at?.toISOString(),
    });
}
