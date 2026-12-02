import type React from "react";

import { Icon } from "@/shared/components/display/icon";
import { inputStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import { SearchCaseSensitiveToggle } from "@/entities/navigation/ui/search-case-sensitive-toggle";

interface SearchResultsFieldProps {
  value: string;
  onChange: (value: string) => void;
  caseSensitive: boolean;
  onCaseSensitiveChange: (caseSensitive: boolean) => void;
  onKeyDown?: React.KeyboardEventHandler<HTMLInputElement>;
  ref?: React.Ref<HTMLInputElement>;
  className?: string;
}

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
    <div role="search" className={classNames("relative", className)}>
      <Icon
        icon="mdi:magnify"
        className="pointer-events-none absolute top-3 left-3 text-accent text-xl"
      />

      <input
        ref={ref}
        autoFocus
        aria-label="Search"
        placeholder="Search for objects by any attribute value"
        autoComplete="off"
        spellCheck={false}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        className={classNames(inputStyle, "h-11 pr-12 pl-10 text-base")}
        data-testid="search-results-input"
      />

      <SearchCaseSensitiveToggle
        isSelected={caseSensitive}
        onChange={onCaseSensitiveChange}
        className="absolute top-1.5 right-1.5"
      />
    </div>
  );
}
