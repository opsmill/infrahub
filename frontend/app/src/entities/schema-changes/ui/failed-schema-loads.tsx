import { Button } from "@infrahub/ui";
import { Link } from "react-router";

import { DateDisplay } from "@/shared/components/display/date-display";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import type { FailedSchemaLoad } from "@/entities/schema-changes/domain/model/schema-change";
import { getLoadedSchemaChanges } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { AttemptStatusText } from "@/entities/schema-changes/ui/attempt-parts";
import { useSchemaChangeLink } from "@/entities/schema-changes/ui/hooks/use-schema-change-link";
import type { useGetFailedSchemaLoads } from "@/entities/schema-changes/ui/queries/get-failed-schema-loads.query";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";

function FailedLoadLink({
  load,
  latest,
  selected,
}: {
  load: FailedSchemaLoad;
  latest: boolean;
  selected: boolean;
}) {
  const branchName = useSchemaChangesBranchName();
  const link = useSchemaChangeLink(load.id, branchName);

  return (
    <Link
      to={link}
      aria-current={selected || undefined}
      className={classNames(
        focusVisibleStyle,
        "group flex flex-col gap-1 rounded-md p-2 text-sm hover:bg-content-strong",
        selected && "bg-selected hover:bg-selected"
      )}
    >
      <span className="flex flex-wrap items-center justify-between gap-1">
        <AttemptStatusText status="FAILED" className="font-medium">
          {latest ? "Last failed load" : "Failed load"}
        </AttemptStatusText>
        <span className="text-foreground-muted text-xs underline decoration-dotted group-hover:decoration-solid">
          View details
        </span>
      </span>
      {load.error && (
        <span className="wrap-anywhere line-clamp-5 text-xs leading-5">{load.error}</span>
      )}
      <DateDisplay
        date={load.created_at}
        fullTimestamp
        className="text-foreground-muted text-xs tabular-nums"
      />
    </Link>
  );
}

export function FailedSchemaLoads({
  query,
  selectedId,
}: {
  query: ReturnType<typeof useGetFailedSchemaLoads>;
  selectedId: string | null;
}) {
  const { data, error, isFetchNextPageError, isFetching, fetchNextPage, refetch, hasNextPage } =
    query;
  const [last, ...older] = getLoadedSchemaChanges(data?.pages ?? []);
  const retry = error && (
    <RetryNotice
      message="Could not read failed schema loads."
      isRetrying={isFetching}
      onRetry={() => (isFetchNextPageError ? fetchNextPage() : refetch())}
    />
  );
  if (!last || (error && !isFetchNextPageError)) return retry;
  return (
    <section aria-label="Failed schema loads" className="border-b p-2">
      <FailedLoadLink load={last} selected={selectedId === last.id} latest />
      {older.length > 0 && (
        <details>
          <summary
            className={classNames(
              focusVisibleStyle,
              "min-h-10 cursor-pointer rounded-md px-2 py-3 text-foreground-muted text-xs hover:bg-content-strong"
            )}
          >
            Earlier failed loads
          </summary>
          {older.map((load) => (
            <FailedLoadLink
              key={load.id}
              load={load}
              selected={selectedId === load.id}
              latest={false}
            />
          ))}
          {retry ||
            (hasNextPage && (
              <Button
                className="min-h-10"
                size="sm"
                variant="outline"
                isPending={isFetching}
                onPress={() => fetchNextPage()}
              >
                Load older attempts
              </Button>
            ))}
        </details>
      )}
    </section>
  );
}
