import { useQueryState } from "nuqs";
import { createContext, use } from "react";
import { createPath, type Location, type To, useNavigate } from "react-router";

import type { QSP } from "@/shared/config/qsp";
import { buildHref } from "@/shared/routing/build-href";

// A lazy route can start loading before React renders the pending navigation.
export const PendingLocationContext = createContext<() => Location | undefined>(() => undefined);

export function useSelectionQuery(key: typeof QSP.BRANCH | typeof QSP.DATETIME) {
  const [value, setValue] = useQueryState(key);
  const getPendingLocation = use(PendingLocationContext);
  const navigate = useNavigate();

  function select(next: string | null) {
    const pending = getPendingLocation();
    if (!pending) {
      setValue(next);
      return;
    }

    // A shallow write to the outgoing page would be lost when the new page loads.
    const destination = createPath(pending);
    const to = buildHref(destination, {}, { [key]: next });
    // Back and Forward already moved the browser to the destination. Keep the next entry.
    navigate(to, { state: pending.state, replace: destination === createPath(window.location) });
  }

  return [value, select] as const;
}

export function usePrepareRedirect() {
  const getPendingLocation = use(PendingLocationContext);
  const navigate = useNavigate();

  return () => {
    // Capture at submission. Shallow selections can change without a router navigation.
    const source = window.location.href;
    return (to: To) => {
      if (!getPendingLocation() && window.location.href === source) {
        navigate(to);
      }
    };
  };
}
