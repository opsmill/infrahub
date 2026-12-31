import React from "react";

import { QSP } from "@/shared/config/qsp";
import { buildHref } from "@/shared/routing/build-href";
import { SelectionNavigationContext } from "@/shared/routing/navigation";
import { TimeFrameContext } from "@/shared/routing/time-frame-provider";

export const UrlBranchContext = React.createContext<string | null>(null);

export interface AppHrefOptions {
  branch?: string | null;
  at?: Date | null;
  query?: Record<string, string | null | undefined> & {
    [QSP.BRANCH]?: never;
    [QSP.DATETIME]?: never;
  };
}

export function useAppHref(extraDefaults?: AppHrefOptions["query"]) {
  const branch = React.use(UrlBranchContext);
  const frame = React.use(TimeFrameContext);
  const navigation = React.use(SelectionNavigationContext);
  const defaults = {
    [QSP.BRANCH]: branch,
    [QSP.DATETIME]: frame?.value,
    ...navigation?.edits,
    ...extraDefaults,
  };

  return (path: string, options: AppHrefOptions = {}) =>
    buildHref(path, defaults, {
      ...options.query,
      [QSP.BRANCH]: options.branch,
      [QSP.DATETIME]: options.at === null ? null : options.at?.toISOString(),
    });
}
