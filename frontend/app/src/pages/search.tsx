import { Button } from "@infrahub/ui";
import { XIcon } from "lucide-react";
import React from "react";
import { useLocation, useNavigate } from "react-router";

import Content from "@/shared/components/layout/content";
import { useDebounce } from "@/shared/hooks/useDebounce";
import { useTitle } from "@/shared/hooks/useTitle";
import { hasModifierKey } from "@/shared/utils/keyboard";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { useSearchResultsParams } from "@/entities/search/ui/hooks/use-search-results-params";
import { isOpenedFromSearchDialog } from "@/entities/search/ui/routing/search-results-urls";
import { SearchResultsField } from "@/entities/search/ui/search-results/search-results-field";
import { SearchResultsList } from "@/entities/search/ui/search-results/search-results-list";

const SEARCH_RESULTS_DEBOUNCE_MS = 300;

export function Component() {
  const appHref = useAppHref();

  const [{ search, caseSensitive }, setParams] = useSearchResultsParams();
  const searchDebounced = useDebounce(search.trim(), SEARCH_RESULTS_DEBOUNCE_MS);
  const fieldRef = React.useRef<HTMLDivElement>(null);
  const resultsRef = React.useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const location = useLocation();

  useTitle(searchDebounced ? `Search results for "${searchDebounced}"` : "Search");

  const focusFirstResult = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== "ArrowDown" || hasModifierKey(event)) return;

    const firstResult = resultsRef.current?.querySelector("a");
    if (!firstResult) return;

    event.preventDefault();
    firstResult.focus();
  };

  const closeSearch = () => {
    // Going back, rather than opening that page again, keeps Back from returning to the search page.
    if (isOpenedFromSearchDialog(location.state)) navigate(-1);
    else navigate(appHref("/"));
  };

  return (
    <Content.Card className="flex min-h-0 grow flex-col overflow-hidden">
      <header className="flex shrink-0 items-center gap-4 border-b p-4">
        <h1 className="text-lg font-semibold">Search</h1>

        <SearchResultsField
          ref={fieldRef}
          value={search}
          onChange={(nextSearch) => setParams({ search: nextSearch })}
          caseSensitive={caseSensitive}
          onCaseSensitiveChange={(nextCaseSensitive) =>
            setParams({ caseSensitive: nextCaseSensitive })
          }
          onKeyDown={focusFirstResult}
          className="max-w-2xl grow"
        />

        <Button
          variant="ghost"
          shape="square"
          aria-label="Close search"
          onPress={closeSearch}
          className="ml-auto shrink-0 text-foreground-muted"
        >
          <XIcon />
        </Button>
      </header>

      <SearchResultsList
        search={searchDebounced}
        caseSensitive={caseSensitive}
        resultsRef={resultsRef}
        onExitTop={() => fieldRef.current?.querySelector("input")?.focus()}
      />
    </Content.Card>
  );
}
