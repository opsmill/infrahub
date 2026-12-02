import { useQueryStates } from "nuqs";

import {
  SearchResultsParsers,
  SearchResultsUrlKeys,
} from "@/entities/navigation/ui/routing/search-results-urls";

export function useSearchResultsParams() {
  return useQueryStates(SearchResultsParsers, {
    urlKeys: SearchResultsUrlKeys,
    // Typing in the search field rewrites the address instead of adding one history entry per keystroke.
    history: "replace",
  });
}
