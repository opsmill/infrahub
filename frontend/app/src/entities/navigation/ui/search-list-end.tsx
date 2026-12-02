import { Button } from "@infrahub/ui";

import { Row } from "@/shared/components/container";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { formatNumberDisplay } from "@/shared/utils/number";

interface SearchListEndProps {
  isLoadingMore: boolean;
  hasFailed: boolean;
  hasMore: boolean;
  loadedCount: number;
  totalCount: number;
  batchSize: number;
  // Left out in a list whose rows are reached with the arrow keys, where a button cannot be.
  onRetry?: () => void;
}

export function SearchListEnd({
  isLoadingMore,
  hasFailed,
  hasMore,
  loadedCount,
  totalCount,
  batchSize,
  onRetry,
}: SearchListEndProps) {
  if (isLoadingMore) {
    return (
      <LoadingIndicator
        message="Loading more objects…"
        className="h-10 text-foreground-muted text-xs"
      />
    );
  }

  if (hasFailed) {
    return (
      <Row className="h-10 justify-center text-foreground-muted text-xs">
        Could not load more objects.
        {onRetry && (
          <Button variant="outline" size="xs" onPress={onRetry}>
            Try again
          </Button>
        )}
      </Row>
    );
  }

  if (hasMore || loadedCount <= batchSize) return null;

  return (
    <Row className="h-10 justify-center text-foreground-muted text-xs">
      End of results · {formatNumberDisplay(totalCount)} objects
    </Row>
  );
}
