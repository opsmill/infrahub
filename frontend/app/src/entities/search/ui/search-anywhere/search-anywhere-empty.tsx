import { useCommandState } from "cmdk";

import { Icon } from "@/shared/components/display/icon";
import { commandItemStyle } from "@/shared/components/ui/command";
import { classNames } from "@/shared/utils/common";

import { useSearchInDocsUrl } from "@/entities/search/ui/hooks/use-search-in-docs-url";
import { useSearchAnywhereContext } from "@/entities/search/ui/search-anywhere/search-anywhere-context";
import { SearchAnywhereGroup } from "@/entities/search/ui/search-anywhere/search-anywhere-group";

export function SearchAnywhereEmpty() {
  const { closeDialog } = useSearchAnywhereContext();
  const query = useCommandState((state) => state.search);
  const searchInDocsUrl = useSearchInDocsUrl();

  if (!searchInDocsUrl) return null;

  // Not a cmdk row: it shows only when cmdk counts no row, so it would need forceMount, and cmdk 1.1.1 keeps a removed forceMount row's value and then selects none of the rows that load later.
  return (
    <SearchAnywhereGroup>
      <a
        role="option"
        aria-selected
        tabIndex={-1}
        href={searchInDocsUrl}
        target="_blank"
        rel="noopener noreferrer"
        onClick={closeDialog}
        className={classNames(commandItemStyle, "bg-highlight text-highlight-foreground")}
      >
        <Icon icon="mdi:book-open-blank-variant-outline" className="shrink-0 text-lg" />
        <span className="min-w-0 truncate">
          Search in docs: <span className="font-semibold">{query}</span>
        </span>
      </a>
    </SearchAnywhereGroup>
  );
}
