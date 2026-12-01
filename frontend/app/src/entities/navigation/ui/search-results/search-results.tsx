import { useRef } from "react";

import Content from "@/shared/components/layout/content";
import { useTitle } from "@/shared/hooks/useTitle";
import { toPageNumber } from "@/shared/utils/table-pagination";

import { useSearchResultsParams } from "@/entities/navigation/ui/hooks/use-search-results-params";
import { SearchCaseSensitiveToggle } from "@/entities/navigation/ui/search-case-sensitive-toggle";
import { SearchResultsList } from "@/entities/navigation/ui/search-results/search-results-list";

export function SearchResults() {
  const [params, setParams] = useSearchResultsParams();
  const search = params.search.trim();
  const { caseSensitive, page } = params;
  const topRef = useRef<HTMLDivElement>(null);

  const title = search ? `Search results for "${search}"` : "Search results";

  useTitle(title);

  const goToPage = (nextPage: number) => {
    setParams({ page: nextPage });
    topRef.current?.scrollIntoView({ block: "start" });
  };

  return (
    <Content.Card className="grow">
      <div ref={topRef} />

      <Content.CardTitle
        title={title}
        end={
          <SearchCaseSensitiveToggle
            isSelected={caseSensitive}
            onChange={(nextCaseSensitive) =>
              setParams({ caseSensitive: nextCaseSensitive, page: null })
            }
          />
        }
      />

      <SearchResultsList
        search={search}
        caseSensitive={caseSensitive}
        page={toPageNumber(page)}
        onPageChange={goToPage}
      />
    </Content.Card>
  );
}
