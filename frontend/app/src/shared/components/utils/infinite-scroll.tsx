import { ScrollArea, type ScrollAreaProps } from "@infrahub/ui";
import React from "react";

export interface InfiniteScrollProps extends ScrollAreaProps {
  hasNextPage: boolean;
  onLoadMore: () => void;
  isFetchingNextPage?: boolean;
  threshold?: number;
}

export const InfiniteScroll = ({
  children,
  hasNextPage,
  onLoadMore,
  isFetchingNextPage,
  threshold = 200,
  ...props
}: InfiniteScrollProps) => {
  const rootRef = React.useRef<HTMLDivElement>(null);
  const loadMoreRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting && hasNextPage && !isFetchingNextPage) {
            onLoadMore();
          }
        });
      },
      {
        root: rootRef.current,
        rootMargin: `0px 0px ${threshold}px 0px`,
      }
    );

    const currentContainer = loadMoreRef.current;
    if (currentContainer) {
      observer.observe(currentContainer);
    }

    return () => {
      observer.disconnect();
    };
  }, [onLoadMore, hasNextPage, isFetchingNextPage, threshold]);

  return (
    <ScrollArea {...props} ref={rootRef}>
      {children}
      <div ref={loadMoreRef} className="-mt-px h-px" aria-hidden="true" />
    </ScrollArea>
  );
};
