export const SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE = 50;

export const SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE = 10;

// How many migration statuses of each operation the list reads to find a failed one: the API's default page.
export const SCHEMA_CHANGE_OPERATION_STATUSES_LIMIT = 50;

export const SCHEMA_CHANGE_STEPS_LIMIT = 10;

// The largest page of steps the API serves, so the steps of a schema change load in the fewest requests.
export const SCHEMA_CHANGE_STEPS_PAGE_SIZE = 50;

export const SCHEMA_CHANGE_VALIDATIONS_LIMIT = 50;

export const SCHEMA_CHANGE_FAILING_NODES_LIMIT = 10;

// The largest page of schema changes the API serves, so a long history and the operation counts of its schema changes load in the fewest requests.
export const SCHEMA_CHANGES_PAGE_SIZE = 50;

// The largest page of migrations the API serves, so the totals of an impact count every planned migration of a step.
export const SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT = 500;

// The largest page of migrations the API serves, so the progress of an apply counts every migration it runs.
export const SCHEMA_CHANGE_APPLY_PROGRESS_LIMIT = 500;

// How often a staged schema change is read again while its impact is calculated or it is applied, because no event reports the end.
export const STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS = 3000;

// The task that a request starts takes a moment to record its work, so the page reads the staged schema change again until it does, for at most this long.
export const STAGED_SCHEMA_CHANGE_START_TIMEOUT_MS = 60_000;

// The largest page of steps the API serves, so the check of a merge loads in the fewest requests.
export const BEFORE_MERGE_STEPS_PAGE_SIZE = 50;

// How often the check of a merge is read again while it runs, because no event reports the end.
export const BEFORE_MERGE_RESULT_POLL_INTERVAL_MS = 3000;

// The task that starts a check takes a moment to record it, so the band reads the check again until it does, for at most this long.
export const BEFORE_MERGE_RESULT_START_TIMEOUT_MS = 60_000;

// The largest page of steps the API serves, so the last merge loads in the fewest requests.
export const MERGE_APPLICATION_STEPS_PAGE_SIZE = 50;

// How often the last merge is read again while it runs, because no event reports the end.
export const MERGE_APPLICATION_POLL_INTERVAL_MS = 3000;
