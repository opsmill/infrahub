import { Command } from "cmdk";
import { useEffect, useState } from "react";

import { useFirstRowSelection } from "@/entities/search/ui/hooks/use-first-row-selection";
import { SearchAnywhereDialog } from "@/entities/search/ui/search-anywhere/search-anywhere-dialog";
import { SearchAnywhereEmpty } from "@/entities/search/ui/search-anywhere/search-anywhere-empty";
import { SearchAnywhereInput } from "@/entities/search/ui/search-anywhere/search-anywhere-input";
import { SearchAnywhereTrigger } from "@/entities/search/ui/search-anywhere/search-anywhere-trigger";

import { SearchActions } from "./search-actions";
import { SearchAnywhereContext } from "./search-anywhere-context";
import { SearchDocs } from "./search-docs";
import { SearchNodes } from "./search-nodes";
import { SearchParentPrefixes } from "./search-parent-prefixes";

export function SearchAnywhere() {
  let [isOpen, setIsOpen] = useState(false);

  function closeDialog() {
    setIsOpen(false);
  }

  function openDialog() {
    setIsOpen(true);
  }

  useEffect(() => {
    const onSearchAnywhereShortcut = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setIsOpen((prev) => !prev);
      }
    };

    document.addEventListener("keydown", onSearchAnywhereShortcut);
    return () => document.removeEventListener("keydown", onSearchAnywhereShortcut);
  }, []);

  return (
    <SearchAnywhereContext
      value={{
        isOpen,
        setIsOpen,
        closeDialog,
        openDialog,
      }}
    >
      <SearchAnywhereTrigger onClick={openDialog} />

      <SearchAnywhereDialog>
        <SearchAnywhereCommand />
      </SearchAnywhereDialog>
    </SearchAnywhereContext>
  );
}

// Rendered inside the dialog, so that each opening starts again from the first row.
function SearchAnywhereCommand() {
  const { listRef, selectedRow, setSelectedRow, onSearchChange, onKeyDown, onPointerMove } =
    useFirstRowSelection();

  return (
    <Command
      shouldFilter={false}
      value={selectedRow}
      onValueChange={setSelectedRow}
      onKeyDown={onKeyDown}
      className="contents"
    >
      <SearchAnywhereInput onValueChange={onSearchChange} />

      <Command.List
        ref={listRef}
        onPointerMove={onPointerMove}
        className="flex min-h-0 flex-col [&>[cmdk-list-sizer]]:contents"
      >
        <SearchAnywhereEmpty />
        <SearchActions />
        <SearchParentPrefixes />
        <SearchNodes />
        <SearchDocs />
      </Command.List>
    </Command>
  );
}
