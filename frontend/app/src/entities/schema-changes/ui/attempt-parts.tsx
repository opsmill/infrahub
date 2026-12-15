import { Button } from "@infrahub/ui";
import { type ReactNode, useState } from "react";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";
import { pluralize } from "@/shared/utils/string";

import type { SchemaChangeMigration } from "@/entities/schema-changes/domain/model/schema-change";
import { getAttemptStatusLook } from "@/entities/schema-changes/ui/attempt.view";
import { formatEnumValue, STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";

const MIGRATIONS_SHOWN = 5;

interface AttemptStatusTextProps {
  status: string;
  /** Before the status: "Last merge:" as a label, or "Apply" read as one phrase with it ("Apply failed"). */
  prefix?: string;
  /** Words in place of the status's own. */
  children?: ReactNode;
  className?: string;
}

/** The status of an attempt or of one of its parts: its icon and its words, in its tone. */
export function AttemptStatusText({ status, prefix, children, className }: AttemptStatusTextProps) {
  const { icon, tone } = getAttemptStatusLook(status);
  const words = formatEnumValue(status);
  const isLabel = prefix?.endsWith(":");

  return (
    <span
      className={classNames(
        "inline-flex items-center gap-1 text-xs",
        STATUS_TONE_TEXT[tone],
        className
      )}
    >
      <Icon icon={icon} aria-hidden="true" className="size-3.5 shrink-0 text-sm" />
      {isLabel && <span className="text-foreground-muted">{prefix}</span>}
      <span>{children ?? (prefix && !isLabel ? `${prefix} ${words.toLowerCase()}` : words)}</span>
    </span>
  );
}

/** The error of an attempt as the backend stores it, line breaks kept; the raw error of an apply in code type. */
export function AttemptError({ children, isRaw = false }: { children: string; isRaw?: boolean }) {
  return (
    <p
      className={classNames(
        "wrap-anywhere whitespace-pre-line rounded-md bg-content-strong px-3 py-2 text-foreground",
        isRaw ? "font-mono text-xs leading-5" : "text-sm"
      )}
    >
      {children}
    </p>
  );
}

/** The migrations that an attempt did not apply, each with its status and errors. */
export function NotAppliedMigrations({ migrations }: { migrations: SchemaChangeMigration[] }) {
  const [isAllShown, setIsAllShown] = useState(false);
  const shown = isAllShown ? migrations : migrations.slice(0, MIGRATIONS_SHOWN);
  const counts = new Map<string, number>();
  for (const { status } of migrations) counts.set(status, (counts.get(status) ?? 0) + 1);

  return (
    <div className="flex flex-col gap-1">
      <span className="text-foreground-muted text-xs">
        {pluralize(migrations.length, "migration")}:{" "}
        {[...counts]
          .map(
            ([status, count]) =>
              `${formatNumberDisplay(count)} ${formatEnumValue(status).toLowerCase()}`
          )
          .join(", ")}
      </span>
      <ul className="flex flex-col gap-1">
        {shown.map((migration) => (
          <li key={migration.id} className="flex min-w-0 flex-col gap-0.5 text-xs">
            <span className="flex min-w-0 flex-wrap items-center gap-x-2">
              <AttemptStatusText status={migration.status} />
              <span className="font-mono">{migration.migration_name}</span>
              <span className="text-foreground-muted">on</span>
              <span className="wrap-anywhere font-mono">{migration.path}</span>
            </span>
            {migration.errors.map((error) => (
              <span key={error} className="wrap-anywhere pl-5 text-danger">
                {error}
              </span>
            ))}
          </li>
        ))}
      </ul>
      {migrations.length > MIGRATIONS_SHOWN && (
        <Button
          variant="ghost"
          size="xs"
          className="self-start"
          onPress={() => setIsAllShown(!isAllShown)}
        >
          {isAllShown
            ? "Show fewer"
            : `Show the other ${formatNumberDisplay(migrations.length - MIGRATIONS_SHOWN)}`}
        </Button>
      )}
    </div>
  );
}
