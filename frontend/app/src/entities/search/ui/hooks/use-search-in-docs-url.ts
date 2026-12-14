import { useCommandState } from "cmdk";

import { getSearchInDocsUrl } from "@/entities/search/ui/routing/search-docs-urls";

export function useSearchInDocsUrl() {
  const rowCount = useCommandState((state) => state.filtered.count);
  const search = useCommandState((state) => state.search);

  if (search === "" || rowCount !== 0) return null;

  return getSearchInDocsUrl(search);
}
