import type { ReactNode } from "react";

/** The line above the history that says what it lists, the same on the page and in the tabs. */
export function SchemaMigrationsIntro({ children }: { children: ReactNode }) {
  return (
    <p className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2.5 text-foreground-muted text-sm">
      {children}
    </p>
  );
}
