export const SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE = 50;

export const SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE = 10;

// How many migration statuses of each operation the list reads to find a failed one: the API's default page.
export const SCHEMA_CHANGE_OPERATION_STATUSES_LIMIT = 50;

export const SCHEMA_CHANGE_STEPS_LIMIT = 10;

export const SCHEMA_CHANGE_VALIDATIONS_LIMIT = 50;

export const SCHEMA_CHANGE_FAILING_NODES_LIMIT = 10;

// The largest page of schema changes the API serves, so a long history loads in the fewest requests.
export const SCHEMA_CHANGES_PAGE_SIZE = 50;

// The largest page of migrations the API serves, so the totals of an impact count every planned migration of a step.
export const SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT = 500;

// The largest page of migrations the API serves, so the progress of an apply counts every migration it runs.
export const SCHEMA_CHANGE_APPLY_PROGRESS_LIMIT = 500;

// How often a staged schema change is read again while its impact is calculated or it is applied, because no event reports the end.
export const STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS = 3000;
