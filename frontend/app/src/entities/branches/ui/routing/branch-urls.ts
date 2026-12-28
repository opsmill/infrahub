import { type AppHrefOptions, useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export type BranchDetailsTab = "data" | "files" | "artifacts" | "schema" | "schema-migrations";

export function useBranchUrls() {
  const href = useAppHref();
  return {
    list: () => href("/branches"),
    details(name: string, tab?: BranchDetailsTab, options?: AppHrefOptions) {
      const path = `/branches/${encodeURIComponent(name)}`;
      return href(tab ? `${path}/${tab}` : path, options);
    },
  };
}
