/** For every query that sets no stale time of its own. */
export const DEFAULT_QUERY_STALE_TIME_MS = 2000;

const DISPLAY_QUERY_STALE_TIME_MS = 30_000;

/** How long after a change a background task can still write results of it, such as a computed attribute. */
const SETTLING_TIME_MS = 30_000;

let lastChangeAt = Number.NEGATIVE_INFINITY;

/** Records that this browser has changed data on the server, or that a task it started has ended. */
export function recordChange() {
  lastChangeAt = Date.now();
}

interface LoadedQuery {
  state: { data: unknown; dataUpdatedAt: number };
}

/**
 * For data that pages only display: no form starts from it, and it decides no action.
 *
 * It is 30 seconds, except for data that a background task can still change: data loaded soon after a change, and a
 * result that the server did not have yet.
 */
export function displayQueryStaleTime({ state }: LoadedQuery): number {
  const loadedAfterChange = state.dataUpdatedAt - lastChangeAt;
  const isSettling = loadedAfterChange >= 0 && loadedAfterChange < SETTLING_TIME_MS;
  return isSettling || state.data === null
    ? DEFAULT_QUERY_STALE_TIME_MS
    : DISPLAY_QUERY_STALE_TIME_MS;
}

export type SharedStaleTime = typeof DEFAULT_QUERY_STALE_TIME_MS | typeof displayQueryStaleTime;
