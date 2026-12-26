import { Button } from "@infrahub/ui";
import type React from "react";

import { CountBadge } from "@/shared/components/display/count-badge";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

interface OperationGroupProps {
  titleId: string;
  title: string;
  dot: string;
  count: number;
  onShow?: () => void;
  children: React.ReactNode;
}

export function OperationGroup({
  titleId,
  title,
  dot,
  count,
  onShow,
  children,
}: OperationGroupProps) {
  return (
    <section aria-labelledby={titleId} className="flex flex-col gap-2">
      <h3
        id={titleId}
        tabIndex={-1}
        className="flex scroll-mt-4 items-center gap-2 font-medium text-sm outline-none"
      >
        <span aria-hidden="true" className={classNames("size-2 rounded-full", dot)} />
        {title}
        <CountBadge count={count} variant="pill" />
      </h3>

      {onShow ? (
        <Button variant="ghost" size="sm" className="self-start" onPress={onShow}>
          Show the {pluralize(count, "operation")}
        </Button>
      ) : (
        <ul className="flex flex-col divide-y overflow-hidden rounded-lg border bg-content">
          {children}
        </ul>
      )}
    </section>
  );
}
