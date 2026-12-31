import { Button } from "@infrahub/ui";
import { type MouseEvent, type ReactElement, useEffect, useRef, useState } from "react";

import { Col } from "@/shared/components/container";
import { Popover, PopoverContent, PopoverTrigger } from "@/shared/components/ui/popover";

// Lets the pointer cross the gap between the count and the list without closing it.
const HOVER_DELAY_MS = 200;

type Item = string | Record<string, string>;

type Render = (item: Item) => ReactElement | null;

interface InlineDisplayProps {
  items: Array<Item>;
  render: Render;
  maxDisplay?: number;
}

const handleRender = (item: Item, render: Render) => {
  if (typeof item === "string") {
    return render ? render(item) : item;
  }

  if (render) {
    return render(item);
  }

  return null;
};

export function InlineDisplay({ items, render, maxDisplay = 3 }: InlineDisplayProps) {
  // A click or key press keeps the list open; hover only previews it, so leaving the count does not close a list the user opened.
  const [isPinned, setIsPinned] = useState(false);
  const [isHovered, setIsHovered] = useState(false);
  const hoverTimer = useRef<ReturnType<typeof setTimeout>>(undefined);

  useEffect(() => () => clearTimeout(hoverTimer.current), []);

  const trimedItems = items.slice(0, maxDisplay);
  const remainingItems = items.slice(maxDisplay);

  const setHoveredAfterDelay = (value: boolean) => {
    clearTimeout(hoverTimer.current);
    hoverTimer.current = setTimeout(() => setIsHovered(value), HOVER_DELAY_MS);
  };

  const close = () => {
    clearTimeout(hoverTimer.current);
    setIsPinned(false);
    setIsHovered(false);
  };

  const handleTriggerClick = (event: MouseEvent) => {
    // The count can sit inside a row link, which must not navigate when the list is opened.
    event.preventDefault();
    event.stopPropagation();

    if (isPinned) {
      close();
      return;
    }

    setIsPinned(true);
  };

  return (
    <div className="flex min-w-0 items-center gap-4">
      <div className="relative flex min-w-0 items-center gap-2">
        {trimedItems.map((item) => handleRender(item, render))}
      </div>

      {!!remainingItems?.length && (
        <Popover
          open={isPinned || isHovered}
          onOpenChange={(open) => {
            if (!open) close();
          }}
        >
          <PopoverTrigger
            asChild
            onClick={handleTriggerClick}
            onMouseEnter={() => setHoveredAfterDelay(true)}
            onMouseLeave={() => setHoveredAfterDelay(false)}
          >
            <Button
              variant="outline"
              size="xs"
              shape="circle"
              aria-label={`Show ${remainingItems.length} more`}
            >{`+${remainingItems?.length}`}</Button>
          </PopoverTrigger>

          <PopoverContent
            align="start"
            onMouseEnter={() => setHoveredAfterDelay(true)}
            onMouseLeave={() => setHoveredAfterDelay(false)}
            onClick={(event) => {
              event.preventDefault();
            }}
          >
            <Col className="max-h-80 overflow-y-auto">
              {remainingItems.map((item) => handleRender(item, render))}
            </Col>
          </PopoverContent>
        </Popover>
      )}
    </div>
  );
}
