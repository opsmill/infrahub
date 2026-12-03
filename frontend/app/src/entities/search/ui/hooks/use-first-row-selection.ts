import type React from "react";
import { useEffect, useRef, useState } from "react";

const SELECTABLE_ROW = '[cmdk-item]:not([aria-disabled="true"])';

// The keys with which cmdk 1.1.1 moves the selection, its Ctrl+N/J/P/K bindings included.
const SELECTION_KEYS = ["ArrowUp", "ArrowDown", "Home", "End"];
const CTRL_SELECTION_KEYS = ["n", "j", "p", "k"];

// Selects the first selectable row of a cmdk list until the user moves the selection, and again after each change of the search text.
export function useFirstRowSelection() {
  const listRef = useRef<HTMLDivElement>(null);
  const [selectedRow, setSelectedRow] = useState("");
  const hasUserMovedSelection = useRef(false);

  useEffect(() => {
    const list = listRef.current;
    if (!list) return;

    // cmdk 1.1.1 keeps the value of a selected row that is removed before it renders, and then selects none of the rows that load later.
    const observer = new MutationObserver(() => {
      if (hasUserMovedSelection.current) return;
      setSelectedRow(list.querySelector(SELECTABLE_ROW)?.getAttribute("data-value") ?? "");
    });
    observer.observe(list, { childList: true, subtree: true });

    return () => observer.disconnect();
  }, []);

  return {
    listRef,
    selectedRow,
    setSelectedRow,
    onSearchChange: () => {
      hasUserMovedSelection.current = false;
    },
    onKeyDown: (event: React.KeyboardEvent) => {
      if (
        SELECTION_KEYS.includes(event.key) ||
        (event.ctrlKey && CTRL_SELECTION_KEYS.includes(event.key))
      ) {
        hasUserMovedSelection.current = true;
      }
    },
    onPointerMove: (event: React.PointerEvent) => {
      if (event.target instanceof Element && event.target.closest(SELECTABLE_ROW)) {
        hasUserMovedSelection.current = true;
      }
    },
  };
}
