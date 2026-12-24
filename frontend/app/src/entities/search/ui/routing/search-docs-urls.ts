import { CONFIG } from "@/shared/config/config";

export function getSearchInDocsUrl(search: string): string {
  return CONFIG.DOCS_SEARCH_URL(search);
}
