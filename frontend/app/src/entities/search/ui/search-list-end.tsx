import { Button, Spinner } from "@infrahub/ui";

import { Row } from "@/shared/components/container";
import { formatNumberDisplay } from "@/shared/utils/number";

interface SearchListEndProps {
  isLoadingMore: boolean;
  hasFailed: boolean;
  hasMore: boolean;
  loadedCount: number;
  batchSize: number;
  // Omitted in a list of options, where the arrow keys cannot reach a button.
  onRetry?: () => void;
}

export function SearchListEnd(props: SearchListEndProps) {
  // Always rendered, so that screen readers announce the loading, the failure and the end of the list;
  // aria-live rather than a status role, which a listbox may not contain.
  return (
    <div aria-live="polite">
      <SearchListEndMessage {...props} />
    </div>
  );
}

function SearchListEndMessage({
  isLoadingMore,
  hasFailed,
  hasMore,
  loadedCount,
  batchSize,
  onRetry,
}: SearchListEndProps) {
  if (isLoadingMore) {
    return (
      <Row className="h-10 justify-center gap-2 text-foreground-muted text-xs">
        {/* Hidden, so that its own status region does not announce "Loading..." a second time. */}
        <Spinner aria-hidden="true" />
        Loading more objects…
      </Row>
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
      End of results · {formatNumberDisplay(loadedCount)} objects
    </Row>
  );
}
