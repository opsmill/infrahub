import { Button } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";
import { formatNumberDisplay } from "@/shared/utils/number";

interface SearchResultsPagerProps {
  page: number;
  offset: number;
  rowCount: number;
  hasMore: boolean;
  isLoading: boolean;
  onPageChange: (page: number) => void;
}

export function SearchResultsPager({
  page,
  offset,
  rowCount,
  hasMore,
  isLoading,
  onPageChange,
}: SearchResultsPagerProps) {
  if (!isLoading && page === 1 && !hasMore) return null;

  return (
    <nav
      aria-label="Search results pagination"
      className="flex flex-wrap items-center justify-between gap-2 border-t pt-2 pr-4 pl-2 text-sm"
    >
      <p className="text-foreground-muted tabular-nums" role="status">
        <SearchResultsPagerStatus
          page={page}
          offset={offset}
          rowCount={rowCount}
          isLoading={isLoading}
        />
      </p>

      <div className="flex items-center gap-1">
        <Button
          variant="outline"
          size="sm"
          isDisabled={isLoading || page <= 1}
          onPress={() => onPageChange(page - 1)}
        >
          <Icon icon="mdi:chevron-left" className="text-base" />
          Previous
        </Button>
        <Button
          variant="outline"
          size="sm"
          isDisabled={isLoading || !hasMore}
          onPress={() => onPageChange(page + 1)}
        >
          Next
          <Icon icon="mdi:chevron-right" className="text-base" />
        </Button>
      </div>
    </nav>
  );
}

interface SearchResultsPagerStatusProps {
  page: number;
  offset: number;
  rowCount: number;
  isLoading: boolean;
}

function SearchResultsPagerStatus({
  page,
  offset,
  rowCount,
  isLoading,
}: SearchResultsPagerStatusProps) {
  if (isLoading) return `Loading page ${page}…`;

  const firstRow = formatNumberDisplay(offset + 1);

  if (rowCount === 1) return `Showing result ${firstRow}`;

  return `Showing results ${firstRow} to ${formatNumberDisplay(offset + rowCount)}`;
}
