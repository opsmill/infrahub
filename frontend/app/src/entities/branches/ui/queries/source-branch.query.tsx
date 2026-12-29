import { useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";
import {
  createContext,
  type Dispatch,
  type ReactNode,
  use,
  useEffect,
  useId,
  useReducer,
} from "react";

import { excludeBranches } from "@/entities/branches/domain/rules/exclude-branches";
import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import {
  branchesByNameAtom,
  deletingBranchIdsState,
  indexBranches,
} from "@/entities/branches/ui/stores/listed-branches.atom";

type Sources = Map<string, { readers: Set<string>; phase: "queued" | "checking" | "done" }>;
type Action =
  { type: "mount" | "unmount"; name: string; reader: string } | { type: "start" | "finish" };

function updateSources(sources: Sources, action: Action): Sources {
  const next = new Map(sources);
  if ("name" in action) {
    const current = sources.get(action.name);
    const readers = new Set(current?.readers);
    if (action.type === "mount") {
      readers.add(action.reader);
      next.set(action.name, { readers, phase: "queued" });
    } else if (current) {
      readers.delete(action.reader);
      if (readers.size) next.set(action.name, { ...current, readers });
      else next.delete(action.name);
    }
    return next;
  }

  // Sources first seen during a request stay queued for the next read.
  for (const [name, source] of sources) {
    if (action.type === "start" && source.phase === "queued")
      next.set(name, { ...source, phase: "checking" });
    if (action.type === "finish" && source.phase === "checking")
      next.set(name, { ...source, phase: "done" });
  }
  return next;
}

const SourceBranches = createContext<{
  dispatch: Dispatch<Action>;
  sources: Sources;
  branches?: ReturnType<typeof indexBranches>;
} | null>(null);

export function SourceBranchesProvider({ children }: { children: ReactNode }) {
  const deletingIds = useAtomValue(deletingBranchIdsState);
  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: branchesQueryKeys.sourceConfirmation(),
    queryFn: fetchAllBranches,
    select: (branches) => indexBranches(excludeBranches(branches, deletingIds)),
    enabled: false,
  });
  const [sources, dispatch] = useReducer(updateSources, new Map());
  useEffect(() => {
    if (isFetching || !Array.from(sources.values()).some((source) => source.phase === "queued"))
      return;
    dispatch({ type: "start" });
    refetch().finally(() => dispatch({ type: "finish" }));
  }, [refetch, isFetching, sources]);

  return (
    <SourceBranches value={{ dispatch, sources, branches: isError ? undefined : data }}>
      {children}
    </SourceBranches>
  );
}

export function useSourceBranch(name?: string | null) {
  const branches = useAtomValue(branchesByNameAtom);
  const known = name ? branches.get(name) : undefined;
  const missing = !known && branches.size ? name : null;
  const confirmation = use(SourceBranches);
  const reader = useId();
  const dispatch = confirmation?.dispatch;
  useEffect(() => {
    if (!missing || !dispatch) return;
    dispatch({ type: "mount", name: missing, reader });
    return () => dispatch({ type: "unmount", name: missing, reader });
  }, [missing, dispatch, reader]);

  // A new label must wait for its own row to register before using an older result.
  const entry = missing ? confirmation?.sources.get(missing) : undefined;
  const checking =
    !!missing && !!confirmation && (entry?.phase !== "done" || !entry.readers.has(reader));
  const confirmed = confirmation?.branches;
  const source =
    known ??
    (missing && !checking && confirmed?.size ? (confirmed.get(missing) ?? null) : undefined);
  return {
    status: source ? "available" : source === null ? "missing" : checking ? "checking" : "failed",
    labelBranch: source === null ? null : name,
    urlBranch: source === null ? undefined : source?.is_default ? null : (name ?? undefined),
  } as const;
}
