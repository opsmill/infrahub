export const CHECK_OBJECT = "CoreCheck";

export const VALIDATION_STATES = {
  QUEUED: "queued",
  IN_PROGRESS: "in_progress",
  COMPLETED: "completed",
};

export const VALIDATION_CONCLUSIONS = {
  UNKNOWN: "unknown",
  FAILURE: "failure",
  SUCCESS: "success",
};

/** How often the checks view refetches while a validator is queued or in progress. */
export const CHECKS_POLL_INTERVAL_MS = 5000;

export const isValidatorRunning = (validator: { state: { value?: string | null } | null }) =>
  validator.state?.value !== VALIDATION_STATES.COMPLETED;
