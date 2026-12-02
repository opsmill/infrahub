import { Command, type Command as CommandPrimitive, useCommandState } from "cmdk";
import { useAtom } from "jotai";
import type React from "react";
import { useNavigate } from "react-router";

import { Icon } from "@/shared/components/display/icon";
import { inputStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import { searchCaseSensitiveAtom } from "@/entities/navigation/stores/search-case-sensitive.atom";
import { getSearchResultsUrl } from "@/entities/navigation/ui/routing/search-results-urls";
import { useSearchAnywhereContext } from "@/entities/navigation/ui/search-anywhere/search-anywhere-context";
import { SearchCaseSensitiveToggle } from "@/entities/navigation/ui/search-case-sensitive-toggle";

export function SearchAnywhereInput({
  className,
  ...props
}: React.ComponentProps<typeof CommandPrimitive.Input>) {
  const [caseSensitive, setCaseSensitive] = useAtom(searchCaseSensitiveAtom);
  const search = useCommandState((state) => state.search).trim();
  const { closeDialog } = useSearchAnywhereContext();
  const navigate = useNavigate();

  const openSearchResults = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== "Enter" || !(event.metaKey || event.ctrlKey)) return;

    // Stops the list from also opening the selected item, also when there is nothing to search for.
    event.preventDefault();
    if (search === "") return;

    navigate(getSearchResultsUrl({ search, caseSensitive }));
    closeDialog();
  };

  return (
    <div className="relative">
      <div className="absolute top-2.5 pl-2.5">
        <Icon icon="mdi:magnify" className="text-accent text-xl" />
      </div>

      <Command.Input
        autoFocus
        placeholder="Search for objects, attributes, schemas, documentations ..."
        className={classNames(inputStyle, "pr-10 pl-9", className)}
        data-testid="search-anywhere-input"
        onKeyDown={openSearchResults}
        {...props}
      />

      <SearchCaseSensitiveToggle
        isSelected={caseSensitive}
        onChange={setCaseSensitive}
        className="absolute top-1 right-1 rounded-lg"
      />
    </div>
  );
}
