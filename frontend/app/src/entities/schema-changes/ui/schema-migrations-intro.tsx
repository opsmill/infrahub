import type { ReactNode } from "react";

/** The line at the top of the view that says what it lists, the same on the page and in the tabs. */
export function SchemaMigrationsIntro({ children }: { children: ReactNode }) {
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-foreground-muted text-sm">
      {children}
    </p>
  );
}
