import { INFRAHUB_DOC_LOCAL } from "@/shared/config/config";

export function getSearchInDocsUrl(search: string): string {
  return `${INFRAHUB_DOC_LOCAL}/search?q=${search}`;
}
