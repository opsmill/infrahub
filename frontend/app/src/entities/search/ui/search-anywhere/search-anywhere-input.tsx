import { Command, type Command as CommandPrimitive, useCommandState } from "cmdk";
import { useAtom } from "jotai";
import type React from "react";
import { useNavigate } from "react-router";

import { Icon } from "@/shared/components/display/icon";
import { inputStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import { searchCaseSensitiveAtom } from "@/entities/search/stores/search-case-sensitive.atom";
import { useSearchInDocsUrl } from "@/entities/search/ui/hooks/use-search-in-docs-url";
import {
  OpenedFromSearchDialogState,
  useSearchResultsUrl,
} from "@/entities/search/ui/routing/search-results-urls";
import { useSearchAnywhereContext } from "@/entities/search/ui/search-anywhere/search-anywhere-context";
import { SearchCaseSensitiveToggle } from "@/entities/search/ui/search-case-sensitive-toggle";

export function SearchAnywhereInput({
  className,
  ...props
}: React.ComponentProps<typeof CommandPrimitive.Input>) {
  const searchResultsUrl = useSearchResultsUrl();

  const [caseSensitive, setCaseSensitive] = useAtom(searchCaseSensitiveAtom);
  const search = useCommandState((state) => state.search).trim();
  const searchInDocsUrl = useSearchInDocsUrl();
  const { closeDialog } = useSearchAnywhereContext();
  const navigate = useNavigate();

  const openSearchResults = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== "Enter" || !(event.metaKey || event.ctrlKey)) return;

    // Stops the list from also opening the selected item, also when there is nothing to search for.
    event.preventDefault();
    if (search === "") return;

    navigate(searchResultsUrl({ search, caseSensitive }), {
      state: OpenedFromSearchDialogState,
    });
    closeDialog();
  };

  // The row that searches the documentation is not a cmdk row, so the field opens it on Enter, except on an Enter that confirms an input method composition, which cmdk 1.1.1 also ignores.
  const openSearchInDocs = (event: React.KeyboardEvent<HTMLInputElement>) => {
    const isComposing = event.nativeEvent.isComposing || event.keyCode === 229;
    if (event.key !== "Enter" || event.metaKey || event.ctrlKey || isComposing) return;
    if (!searchInDocsUrl) return;

    event.preventDefault();
    window.open(searchInDocsUrl, "_blank", "rel=noopener noreferrer, popup=false");
    closeDialog();
  };

  return (
    <div className="relative">
      <div className="absolute top-2.5 pl-2.5">
        <Icon icon="mdi:magnify" className="text-xl text-accent" />
      </div>

      <Command.Input
        autoFocus
        placeholder="Search for objects, attributes, schemas, documentations ..."
        className={classNames(inputStyle, "pr-10 pl-9", className)}
        data-testid="search-anywhere-input"
        onKeyDown={(event) => {
          openSearchResults(event);
          openSearchInDocs(event);
        }}
        {...props}
      />

      <SearchCaseSensitiveToggle
        isSelected={caseSensitive}
        onChange={setCaseSensitive}
        className="absolute top-1.5 right-1.5"
      />
    </div>
  );
}
