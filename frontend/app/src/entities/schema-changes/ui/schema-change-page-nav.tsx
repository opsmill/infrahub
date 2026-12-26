import { Button } from "@infrahub/ui";

import { formatNumberDisplay } from "@/shared/utils/number";
import { pluralize } from "@/shared/utils/string";
import { getPageWindow, getTotalPages } from "@/shared/utils/table-pagination";

interface SchemaChangePageNavProps {
  /** The accessible name of the navigation. */
  label: string;
  page: number;
  pageSize: number;
  count: number;
  /** The word for one item, such as "migration". */
  unit: string;
  onPageChange: (page: number) => void;
}

/** The range of items that a page shows, with buttons to the previous and the next page. */
export function SchemaChangePageNav({
  label,
  page,
  pageSize,
  count,
  unit,
  onPageChange,
}: SchemaChangePageNavProps) {
  const { firstRow, lastRow } = getPageWindow(page, pageSize, count);
  const lastPage = getTotalPages(count, pageSize);

  return (
    <nav
      aria-label={label}
      className="flex items-center justify-between gap-2 rounded-md border bg-content px-3 py-1.5 text-foreground-muted text-xs"
    >
      <span className="tabular-nums">
        {formatNumberDisplay(firstRow)}–{formatNumberDisplay(lastRow)} of {pluralize(count, unit)}
      </span>
      {/* Focusable when unavailable, so the focus stays on the button that reached the first or the last page. */}
      <span className="flex gap-1">
        <Button
          variant="ghost"
          size="sm"
          isDisabledAndFocusable={page <= 1}
          onPress={() => onPageChange(page - 1)}
        >
          Previous
        </Button>
        <Button
          variant="ghost"
          size="sm"
          isDisabledAndFocusable={page >= lastPage}
          onPress={() => onPageChange(page + 1)}
        >
          Next
        </Button>
      </span>
    </nav>
  );
}
