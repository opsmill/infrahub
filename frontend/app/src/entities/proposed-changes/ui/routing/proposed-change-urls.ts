import { QSP } from "@/shared/config/qsp";
import { type AppHrefOptions, useAppHref } from "@/shared/routing/use-app-href";

export type ProposedChangeDetailsTab =
  "data" | "files" | "artifacts" | "schema" | "schema-migrations" | "checks" | "tasks";

const path = "/proposed-changes";

export function getProposedChangePath(id?: string, tab?: string) {
  if (!id) return path;
  return tab ? `${path}/${id}/${tab}` : `${path}/${id}`;
}

export function useProposedChangeUrls() {
  const href = useAppHref();
  return {
    list: (options?: AppHrefOptions) => href(path, options),
    create: (sourceBranch?: string) =>
      href(`${path}/new`, { query: { [QSP.SOURCE_BRANCH]: sourceBranch } }),
    details(id: string, tab?: ProposedChangeDetailsTab, options?: AppHrefOptions) {
      return href(getProposedChangePath(id, tab), options);
    },
  };
}
