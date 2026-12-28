import { createSerializer, parseAsBoolean, parseAsString } from "nuqs";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export const SEARCH_RESULTS_PATH = "/search";

export const SearchResultsParsers = {
  search: parseAsString.withDefault(""),
  caseSensitive: parseAsBoolean.withDefault(false),
} as const;

export const SearchResultsUrlKeys = {
  search: "q",
  caseSensitive: "case_sensitive",
} as const;

const serializeSearchResultsParams = createSerializer(SearchResultsParsers, {
  urlKeys: SearchResultsUrlKeys,
});

interface SearchResultsUrlParams {
  search: string;
  caseSensitive: boolean;
}

export function useSearchResultsUrl() {
  const appHref = useAppHref();

  return ({ search, caseSensitive }: SearchResultsUrlParams) => {
    return appHref(serializeSearchResultsParams(SEARCH_RESULTS_PATH, { search, caseSensitive }));
  };
}

const OPENED_FROM_SEARCH_DIALOG_KEY = "openedFromSearchDialog";

// History state of a search page opened from the search dialog, so that closing the page can return to the page below the dialog.
export const OpenedFromSearchDialogState = { [OPENED_FROM_SEARCH_DIALOG_KEY]: true } as const;

export function isOpenedFromSearchDialog(state: unknown): boolean {
  return typeof state === "object" && state !== null && OPENED_FROM_SEARCH_DIALOG_KEY in state;
}
