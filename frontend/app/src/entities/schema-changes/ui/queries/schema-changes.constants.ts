export const SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE = 50;

export const SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE = 10;

// How many migration statuses of each operation the list reads to find a failed one: the API's default page.
export const SCHEMA_CHANGE_OPERATION_STATUSES_LIMIT = 50;

export const SCHEMA_CHANGE_STEPS_LIMIT = 10;

export const SCHEMA_CHANGE_VALIDATIONS_LIMIT = 50;

export const SCHEMA_CHANGE_FAILING_NODES_LIMIT = 10;

// The largest page of schema changes the API serves, so finding a moved schema change takes the fewest requests.
export const SCHEMA_CHANGE_LOOKUP_LIMIT = 50;

// Each failed read can have searched the whole history, so a read is retried once at most.
export const SCHEMA_CHANGE_READ_MAX_RETRIES = 1;
