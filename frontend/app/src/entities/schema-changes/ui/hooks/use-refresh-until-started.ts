import { type QueryKey, useQueryClient } from "@tanstack/react-query";
import { useEffect, useEffectEvent, useState } from "react";

interface RefreshUntilStartedParams {
  /** What the task that a request starts changes once it records its work, such as a state and a time. */
  mark: string;
  /** The queries to read again while the task has not changed the mark. */
  queryKey: QueryKey;
  intervalMs: number;
  /** How long to wait for the task to change the mark before the button is offered again. */
  timeoutMs: number;
}

/**
 * Reads the queries again until the task that a request started has changed the mark, so the button
 * that sent the request stays pending until the page shows the task, instead of sending it twice.
 */
export function useRefreshUntilStarted({
  mark,
  queryKey,
  intervalMs,
  timeoutMs,
}: RefreshUntilStartedParams) {
  const queryClient = useQueryClient();
  const [requestedFrom, setRequestedFrom] = useState<string | null>(null);
  const isWaiting = requestedFrom !== null && requestedFrom === mark;
  const refreshQueries = useEffectEvent(() => queryClient.invalidateQueries({ queryKey }));

  useEffect(() => {
    if (!isWaiting) return;
    const refresh = setInterval(refreshQueries, intervalMs);
    const giveUp = setTimeout(() => setRequestedFrom(null), timeoutMs);
    return () => {
      clearInterval(refresh);
      clearTimeout(giveUp);
    };
  }, [isWaiting, intervalMs, timeoutMs]);

  return { waitForStart: () => setRequestedFrom(mark), isWaiting };
}
