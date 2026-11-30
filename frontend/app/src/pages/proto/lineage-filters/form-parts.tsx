import { SelectTrigger } from "@infrahub/ui";
import type React from "react";

import { classNames } from "@/shared/utils/common";

/** A filter form reads as one sentence on top ("Owner of Device is"), with the choices below it. */
export function SentenceForm({
  sentence,
  children,
  className,
}: {
  sentence: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={classNames("flex w-84 flex-col gap-2 p-2", className)}>
      <div className="flex items-center gap-0.5 text-sm">{sentence}</div>
      {children}
    </div>
  );
}

/** A select that sits inside the sentence like a word you can change. */
export function InlineSelectTrigger() {
  return (
    <SelectTrigger className="h-auto min-h-auto rounded-md border-transparent bg-transparent px-1 py-0.5 font-medium text-accent shadow-none data-hovered:bg-highlight" />
  );
}
