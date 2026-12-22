import { ScrollArea } from "@infrahub/ui";
import { Command } from "cmdk";
import type React from "react";

import { Col } from "@/shared/components/container";
import { classNames } from "@/shared/utils/common";

interface SearchAnywhereGroupProps extends React.ComponentProps<typeof Command.Group> {
  viewportRef?: React.Ref<HTMLDivElement>;
  footer?: React.ReactNode;
  listEnd?: React.ReactNode;
}

export function SearchAnywhereGroup({
  heading,
  className,
  viewportRef,
  footer,
  listEnd,
  ...props
}: SearchAnywhereGroupProps) {
  return (
    <Col
      className={classNames(
        "mt-2 min-h-0 shrink-0 gap-0 overflow-hidden rounded-xl border bg-input shadow-card",
        className
      )}
    >
      <ScrollArea ref={viewportRef} className="flex min-h-0 flex-col">
        <Command.Group
          heading={
            heading && (
              <span className="block px-2 py-1.5 font-medium text-subtle text-xs">{heading}</span>
            )
          }
          className="p-2"
          {...props}
        />
        {listEnd}
      </ScrollArea>

      {footer && <div className="shrink-0 border-t p-1">{footer}</div>}
    </Col>
  );
}
