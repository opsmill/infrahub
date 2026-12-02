import type React from "react";

import { Icon } from "@/shared/components/display/icon";
import { SearchFieldGroup, SearchFieldInput } from "@/shared/components/inputs/search-input";

import { SearchCaseSensitiveToggle } from "@/entities/navigation/ui/search-case-sensitive-toggle";

interface SearchResultsFieldProps {
  value: string;
  onChange: (value: string) => void;
  caseSensitive: boolean;
  onCaseSensitiveChange: (caseSensitive: boolean) => void;
  onKeyDown?: React.KeyboardEventHandler<HTMLInputElement>;
  ref?: React.Ref<HTMLDivElement>;
  className?: string;
}

// Built without the search field of React Aria, which empties the field on Escape and would drop the search.
export function SearchResultsField({
  value,
  onChange,
  caseSensitive,
  onCaseSensitiveChange,
  onKeyDown,
  ref,
  className,
}: SearchResultsFieldProps) {
  return (
    <div ref={ref} role="search" className={className}>
      <SearchFieldGroup className="h-11 py-0 pr-1.5 pl-3">
        <Icon icon="mdi:magnify" className="shrink-0 text-accent text-xl" />
        <SearchFieldInput
          aria-label="Search"
          autoFocus
          placeholder="Search for objects by any attribute value"
          autoComplete="off"
          spellCheck={false}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={onKeyDown}
          className="text-base"
          data-testid="search-results-input"
        />
        <SearchCaseSensitiveToggle
          isSelected={caseSensitive}
          onChange={onCaseSensitiveChange}
          className="shrink-0"
        />
      </SearchFieldGroup>
    </div>
  );
}
