import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useAtomValue, useStore } from "jotai";
import React from "react";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { excludeBranches } from "@/entities/branches/domain/rules/exclude-branches";
import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import {
  branchesByNameAtom,
  deletingBranchIdsState,
  indexBranches,
} from "@/entities/branches/ui/stores/listed-branches.atom";

type Source = Pick<BranchListItem, "id" | "is_default"> | null | undefined;
type Reader = { name: string; notify: (source: Source) => void };

function sameSource(previous: Source, next: Source) {
  if (!previous || !next) return previous === next;
  return previous.id === next.id && previous.is_default === next.is_default;
}

function createSourceSubscription(client: QueryClient, store: ReturnType<typeof useStore>) {
  const readers = new Set<Reader>();
  let running = false;
  let queued = false;

  async function refresh() {
    const queryKey = branchesQueryKeys.sourceConfirmation();
    // A previous provider may still have a request in flight when the user returns.
    const previous = client.getQueryCache().find({ queryKey });
    if (previous && previous.state.fetchStatus !== "idle") {
      await previous.promise?.catch(() => undefined);
    }
    while (queued && readers.size) {
      queued = false;
      // Rows mounted during the request need a later read, even for the same name.
      const batch = [...readers];
      const branches = await client
        .query({
          queryKey,
          queryFn: fetchAllBranches,
          staleTime: 0,
        })
        .catch(() => undefined);
      const listed = excludeBranches(branches ?? [], store.get(deletingBranchIdsState));
      const confirmed = listed.length ? indexBranches(listed) : undefined;

      for (const reader of batch) {
        if (readers.has(reader)) {
          reader.notify(confirmed ? (confirmed.get(reader.name) ?? null) : undefined);
        }
      }
    }
    running = false;
  }

  return (reader: Reader) => {
    readers.add(reader);
    queued = true;
    if (!running) {
      running = true;
      queueMicrotask(refresh);
    }
    return () => {
      readers.delete(reader);
    };
  };
}

const SourceBranches = React.createContext<ReturnType<typeof createSourceSubscription> | null>(
  null
);

interface SourceBranchesProviderProps {
  children: React.ReactNode;
}

export function SourceBranchesProvider({ children }: SourceBranchesProviderProps) {
  const client = useQueryClient();
  const store = useStore();
  const [subscribe] = React.useState(() => createSourceSubscription(client, store));
  return <SourceBranches value={subscribe}>{children}</SourceBranches>;
}

export function useSourceBranch(name?: string | null) {
  const branches = useAtomValue(branchesByNameAtom);
  const deletingIds = useAtomValue(deletingBranchIdsState);
  const known = name ? branches.get(name) : undefined;
  const missing = !known && branches.size ? name : null;
  const subscribe = React.use(SourceBranches);
  const [answer, setAnswer] = React.useState<{ name: string; source: Source }>();
  if (answer && answer.name !== missing) setAnswer(undefined);

  React.useEffect(() => {
    if (!missing || !subscribe) return;
    let previous: Source | "checking" = "checking";
    return subscribe({
      name: missing,
      notify(source) {
        if (previous !== "checking" && sameSource(previous, source)) return;
        previous = source;
        setAnswer({ name: missing, source });
      },
    });
  }, [missing, subscribe]);

  const checking = !!missing && !!subscribe && answer?.name !== missing;
  const confirmed = answer?.name === missing ? answer?.source : undefined;
  const source = known ?? (confirmed && deletingIds.includes(confirmed.id) ? null : confirmed);
  const status = source
    ? "available"
    : source === null
      ? "missing"
      : checking
        ? "checking"
        : "failed";
  return {
    status,
    labelBranch: source === null || !name ? null : { name, status },
    urlBranch: source === null ? undefined : source?.is_default ? null : (name ?? undefined),
  } as const;
}
