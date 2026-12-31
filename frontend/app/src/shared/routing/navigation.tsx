import { useQueryState } from "nuqs";
import React from "react";
import { type createBrowserRouter, createPath, type To, useNavigate } from "react-router";

import type { QSP } from "@/shared/config/qsp";
import { buildHref, mergeSearch } from "@/shared/routing/build-href";

type SelectionKey = typeof QSP.BRANCH | typeof QSP.DATETIME;
type Edits = Partial<Record<SelectionKey, string | null>>;

export const SelectionNavigationContext = React.createContext<{
  edits: Edits | undefined;
  getLocationKey: () => string;
  isPending: () => boolean;
  waitForIdle: () => Promise<void>;
  selectPending: (key: SelectionKey, value: string | null) => boolean;
} | null>(null);

function hasReturnPath(state: unknown): state is { from: { search: string } } {
  if (!state || typeof state !== "object" || !("from" in state)) return false;
  const { from } = state;
  return !!from && typeof from === "object" && "search" in from && typeof from.search === "string";
}

function updateReturnPath(state: unknown, edits: Edits) {
  if (!hasReturnPath(state)) return state;
  const { from } = state;
  return { ...state, from: { ...from, search: mergeSearch(from.search, {}, edits) } };
}

interface SelectionNavigationProviderProps {
  router: ReturnType<typeof createBrowserRouter>;
  children: React.ReactNode;
}

export function SelectionNavigationProvider({
  router,
  children,
}: SelectionNavigationProviderProps) {
  const [edits, setEdits] = React.useState<Edits>();
  const last = React.useRef<{ key: string; edits: Edits } | null>(null);

  React.useEffect(
    () =>
      router.subscribe(({ navigation }) => {
        const previous = last.current;
        const pending = navigation.location;
        if (!previous || previous.key === pending?.key) return;

        // A second pending link can inherit the selection, including in the login return path.
        const params = new URLSearchParams(
          hasReturnPath(pending?.state) ? pending.state.from.search : pending?.search
        );
        const inherited = Object.fromEntries(
          Object.entries(previous.edits).filter(([key, value]) => params.get(key) === value)
        );
        if (pending && Object.keys(inherited).length) {
          last.current = {
            key: pending.key,
            edits: inherited,
          };
          setEdits(inherited);
        } else {
          last.current = null;
          setEdits(undefined);
        }
      }),
    [router]
  );

  // A lazy route can start loading before React renders the pending navigation.
  function selectPending(key: SelectionKey, value: string | null) {
    const { location: pending, historyAction } = router.state.navigation;
    if (!pending) return false;

    const destination = createPath(pending);
    // Back and Forward already moved the address bar before the first edit.
    const replace = historyAction !== "PUSH";
    const next = { ...last.current?.edits, [key]: value };
    const to = buildHref(destination, {}, next);
    router.navigate(to, { state: updateReturnPath(pending.state, next), replace });
    const target = router.state.navigation.location;
    if (target) {
      last.current = { key: target.key, edits: next };
      setEdits(next);
    }
    return true;
  }

  function waitForIdle() {
    if (!router.state.navigation.location) return Promise.resolve();
    return new Promise<void>((resolve) => {
      const unsubscribe = router.subscribe(({ navigation }) => {
        if (navigation.location) return;
        unsubscribe();
        resolve();
      });
    });
  }

  return (
    <SelectionNavigationContext
      value={{
        edits,
        selectPending,
        waitForIdle,
        getLocationKey: () => router.state.location.key,
        isPending: () => !!router.state.navigation.location,
      }}
    >
      {children}
    </SelectionNavigationContext>
  );
}

export function useSelectionQuery(key: SelectionKey) {
  const [value, setValue] = useQueryState(key);
  const navigation = React.use(SelectionNavigationContext);

  function select(next: string | null) {
    if (!navigation?.selectPending(key, next)) setValue(next);
  }

  return [value, select] as const;
}

export function usePrepareRedirect() {
  const navigation = React.use(SelectionNavigationContext);
  const navigate = useNavigate();

  return () => {
    // Shallow selections can change without a router navigation.
    const source = window.location.href;
    return (to: To) => {
      if (!navigation?.isPending() && window.location.href === source) {
        navigate(to);
      }
    };
  };
}
