import type { HTMLAttributes } from "react";

import { classNames } from "@/shared/utils/common";

export function Skeleton({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={classNames("bg-custom-blue-700/20 animate-skeleton rounded-md", className)}
      {...props}
    />
  );
}
