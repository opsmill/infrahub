/** For every query that sets no stale time of its own, while nothing is changing. */
export const DEFAULT_QUERY_STALE_TIME_MS = 30_000;

/** For data that must be recent on every open, and for every query while server data is changing. */
export const LIVE_QUERY_STALE_TIME_MS = 2000;

/** Background tasks write the results of a change after the server has answered, usually within this time. */
const CHANGE_WINDOW_MS = 60_000;

let lastChangeAt = Number.NEGATIVE_INFINITY;

export function markServerDataAsChanging() {
  lastChangeAt = Date.now();
}

export function getDefaultQueryStaleTime() {
  const isChanging = Date.now() - lastChangeAt < CHANGE_WINDOW_MS;
  return isChanging ? LIVE_QUERY_STALE_TIME_MS : DEFAULT_QUERY_STALE_TIME_MS;
}
