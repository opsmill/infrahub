import { useSetAtom } from "jotai";
import React from "react";

import Content from "@/shared/components/layout/content";
import { useDebounce } from "@/shared/hooks/useDebounce";
import { useTitle } from "@/shared/hooks/useTitle";

import { searchCaseSensitiveAtom } from "@/entities/navigation/stores/search-case-sensitive.atom";
import { useSearchResultsParams } from "@/entities/navigation/ui/hooks/use-search-results-params";
import { SearchResultsField } from "@/entities/navigation/ui/search-results/search-results-field";
import { SearchResultsList } from "@/entities/navigation/ui/search-results/search-results-list";

export const SEARCH_RESULTS_DEBOUNCE_MS = 300;

export function SearchResults() {
  const [{ search, caseSensitive }, setParams] = useSearchResultsParams();
  const setCaseSensitivePreference = useSetAtom(searchCaseSensitiveAtom);
  const searchDebounced = useDebounce(search.trim(), SEARCH_RESULTS_DEBOUNCE_MS);
  const fieldRef = React.useRef<HTMLInputElement>(null);
  const resultsRef = React.useRef<HTMLDivElement>(null);

  useTitle(searchDebounced ? `Search results for "${searchDebounced}"` : "Search");

  const changeCaseSensitive = (nextCaseSensitive: boolean) => {
    setParams({ caseSensitive: nextCaseSensitive });
    // The search dialog opens with the case setting chosen last, here or in the dialog.
    setCaseSensitivePreference(nextCaseSensitive);
  };

  const focusFirstResult = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== "ArrowDown") return;

    const firstResult = resultsRef.current?.querySelector("a");
    if (!firstResult) return;

    event.preventDefault();
    firstResult.focus();
  };

  return (
    <Content.Card className="flex min-h-0 grow flex-col overflow-hidden">
      <header className="flex shrink-0 items-center gap-4 border-b p-4">
        <h1 className="font-semibold text-lg">Search</h1>

        <SearchResultsField
          ref={fieldRef}
          value={search}
          onChange={(nextSearch) => setParams({ search: nextSearch })}
          caseSensitive={caseSensitive}
          onCaseSensitiveChange={changeCaseSensitive}
          onKeyDown={focusFirstResult}
          className="max-w-2xl grow"
        />
      </header>

      <SearchResultsList
        search={searchDebounced}
        caseSensitive={caseSensitive}
        resultsRef={resultsRef}
        onExitTop={() => fieldRef.current?.focus()}
      />
    </Content.Card>
  );
}
