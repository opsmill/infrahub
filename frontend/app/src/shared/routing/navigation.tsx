import { useQueryState } from "nuqs";
import { createContext, type ReactNode, use, useEffect, useRef, useState } from "react";
import { type createBrowserRouter, createPath, type To, useNavigate } from "react-router";

import type { QSP } from "@/shared/config/qsp";
import { buildHref } from "@/shared/routing/build-href";

type SelectionKey = typeof QSP.BRANCH | typeof QSP.DATETIME;
type Edits = Partial<Record<SelectionKey, string | null>>;

export const SelectionNavigationContext = createContext<{
  edits: Edits | undefined;
  isPending: () => boolean;
  selectPending: (key: SelectionKey, value: string | null) => boolean;
} | null>(null);

export function SelectionNavigationProvider({
  router,
  children,
}: {
  router: ReturnType<typeof createBrowserRouter>;
  children: ReactNode;
}) {
  const [edits, setEdits] = useState<Edits>();
  const last = useRef<{ key: string; replace: boolean; edits: Edits } | null>(null);

  useEffect(
    () =>
      router.subscribe(({ navigation }) => {
        const previous = last.current;
        const pending = navigation.location;
        if (!previous || previous.key === pending?.key) return;

        // Another slow link can inherit a selection before either route commits.
        const params = new URLSearchParams(pending?.search);
        const inherited = Object.fromEntries(
          Object.entries(previous.edits).filter(([key, value]) => params.get(key) === value)
        );
        if (pending && Object.keys(inherited).length) {
          last.current = {
            key: pending.key,
            replace: createPath(pending) === createPath(window.location),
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
    const pending = router.state.navigation.location;
    if (!pending) return false;

    const destination = createPath(pending);
    // Back and Forward already moved the address bar before the first edit.
    const replace = last.current?.replace ?? destination === createPath(window.location);
    const next = { ...last.current?.edits, [key]: value };
    const to = buildHref(destination, {}, next);
    router.navigate(to, { state: pending.state, replace });
    const target = router.state.navigation.location;
    if (target) {
      last.current = { key: target.key, replace, edits: next };
      setEdits(next);
    }
    return true;
  }

  return (
    <SelectionNavigationContext
      value={{ edits, selectPending, isPending: () => !!router.state.navigation.location }}
    >
      {children}
    </SelectionNavigationContext>
  );
}

export function useSelectionQuery(key: SelectionKey) {
  const [value, setValue] = useQueryState(key);
  const navigation = use(SelectionNavigationContext);

  function select(next: string | null) {
    if (!navigation?.selectPending(key, next)) setValue(next);
  }

  return [value, select] as const;
}

export function usePrepareRedirect() {
  const navigation = use(SelectionNavigationContext);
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
