import { createContext, use } from "react";

import { QSP } from "@/shared/config/qsp";
import { buildHref } from "@/shared/routing/build-href";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

export const UrlBranchContext = createContext<string | null>(null);

export interface AppHrefOptions {
  branch?: string | null;
  at?: Date | null;
  query?: Record<string, string | null | undefined>;
}

export function useAppHref(extraDefaults?: AppHrefOptions["query"]) {
  const branch = use(UrlBranchContext);
  const at = useTimeFrameDate();
  const defaults = {
    [QSP.BRANCH]: branch,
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
