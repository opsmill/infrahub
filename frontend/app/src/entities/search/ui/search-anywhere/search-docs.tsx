import { useCommandState } from "cmdk";

import { INFRAHUB_API_SERVER_URL } from "@/shared/config/config";
import { useDebounce } from "@/shared/hooks/useDebounce";

import { useGetSearchDocs } from "@/entities/search/ui/queries/search-docs.query";
import { SearchAnywhereGroup } from "@/entities/search/ui/search-anywhere/search-anywhere-group";
import { SearchAnywhereItem } from "@/entities/search/ui/search-anywhere/search-anywhere-item";

export const SearchDocs = () => {
  const query = useCommandState((state) => state.search);
  const queryDebounced = useDebounce(query.trim(), 300);
  const { data: results, error, isPending } = useGetSearchDocs({ query: queryDebounced });

  if (query.trim() === "") {
    return null;
  }

  if (isPending) {
    return (
      <SearchAnywhereGroup heading="Documentation">
        <SearchAnywhereItem to="" disabled>
          Loading...
        </SearchAnywhereItem>
      </SearchAnywhereGroup>
    );
  }

  if (error || results.length === 0) return null;

  return (
    <SearchAnywhereGroup heading="Documentation">
      {results.map((doc) => {
        const breadcrumb = doc.breadcrumb.slice(1).join(" > ");

        return (
          <SearchAnywhereItem
            key={doc.title + doc.url}
            value={doc.url}
            to={INFRAHUB_API_SERVER_URL + doc.url}
            className="flex-col items-start gap-0"
          >
            <div title={doc.title} className="max-w-full truncate font-medium text-sm">
              {doc.title}
            </div>
            <div title={breadcrumb} className="max-w-full truncate text-foreground-muted text-xs">
              {breadcrumb}
            </div>
          </SearchAnywhereItem>
        );
      })}
    </SearchAnywhereGroup>
  );
};
