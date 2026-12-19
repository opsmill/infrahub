import { ChevronDownIcon } from "lucide-react";
import type React from "react";
import { Button, Disclosure, DisclosurePanel } from "react-aria-components";

import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

export function MetadataList({ children }: { children: React.ReactNode }) {
  return <dl className="divide-y divide-border-strong text-xs">{children}</dl>;
}

interface MetadataRowProps {
  label: string;
  children: React.ReactNode;
}

export function MetadataRow({ label, children }: MetadataRowProps) {
  return (
    <Disclosure className="group flex flex-wrap">
      <dt className="whitespace-nowrap p-2 text-foreground-muted">{label}</dt>
      {children}
    </Disclosure>
  );
}

export function MetadataRowValue({ children }: { children: React.ReactNode }) {
  return (
    <dd className="flex min-w-0 flex-1 justify-end p-2 text-right">
      <div className="min-w-0">{children}</div>
    </dd>
  );
}

export function MetadataRowInput({ children }: { children: React.ReactNode }) {
  return <dd className="flex min-w-0 flex-1 justify-end p-1">{children}</dd>;
}

export function MetadataRowTrigger({ children }: { children: React.ReactNode }) {
  return (
    <dd className="flex min-w-0 flex-1 justify-end p-2 text-right">
      <Button
        slot="trigger"
        className={classNames(
          "-mr-1 flex min-w-0 max-w-full cursor-pointer items-center gap-1.5 rounded-md px-1 transition-colors aria-expanded:bg-border data-hovered:bg-border",
          focusVisibleStyle
        )}
      >
        {children}
        <ChevronDownIcon
          aria-hidden
          className="size-3.5 shrink-0 text-foreground-muted transition-transform group-data-expanded:rotate-180 motion-reduce:transition-none"
        />
      </Button>
    </dd>
  );
}

export function MetadataRowPanel({ children }: { children: React.ReactNode }) {
  return (
    <dd className="min-w-0 basis-full">
      <DisclosurePanel>
        <div className="px-2 pb-2">
          <div className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-content text-left">
            {children}
          </div>
        </div>
      </DisclosurePanel>
    </dd>
  );
}

interface MetadataCardLineProps {
  children: React.ReactNode;
  className?: string;
}

export function MetadataCardLine({ children, className }: MetadataCardLineProps) {
  return (
    <div className={classNames("flex min-w-0 flex-wrap items-center gap-1.5 px-3 py-2", className)}>
      {children}
    </div>
  );
}
