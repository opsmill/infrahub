import { QSP } from "@/shared/config/qsp";

import { type AppHrefOptions, useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export type ProposedChangeDetailsTab =
  "data" | "files" | "artifacts" | "schema" | "schema-migrations" | "checks" | "tasks";

export function useProposedChangeUrls() {
  const href = useAppHref();
  const path = "/proposed-changes";
  return {
    list: (options?: AppHrefOptions) => href(path, options),
    create: (sourceBranch?: string) =>
      href(`${path}/new`, { query: { [QSP.SOURCE_BRANCH]: sourceBranch } }),
    details(id: string, tab?: ProposedChangeDetailsTab, options?: AppHrefOptions) {
      const detail = `${path}/${id}`;
      return href(tab ? `${detail}/${tab}` : detail, options);
    },
  };
}
