const WHOLE_NUMBER = /^\d+$/;
const MINUTE_STEP = /^\*\/(\d+)$/;
const CRON_ON_ANY_DAY = /^(\S+)\s+(\S+)\s+\*\s+\*\s+\*$/;

const MINUTES_PER_HOUR = 60;
const HOURS_PER_DAY = 24;

const toTwoDigits = (value: number) => String(value).padStart(2, "0");

const toNumberBelow = (value: string, limit: number) =>
  WHOLE_NUMBER.test(value) && Number(value) < limit ? Number(value) : null;

/**
 * Says in words when a cron schedule starts a run, for the minute, hourly and daily patterns, and
 * returns null for any other expression.
 *
 * The time is in UTC, because the task manager runs a schedule that has no timezone in UTC.
 */
export function describeCronSchedule(cron: string): string | null {
  const match = CRON_ON_ANY_DAY.exec(cron.trim());
  if (!match) return null;

  const [, minute = "", hour = ""] = match;

  if (hour === "*") {
    if (minute === "*") return "Every minute";

    const step = MINUTE_STEP.exec(minute)?.[1];
    if (step !== undefined) {
      const minutes = Number(step);
      // A step restarts at minute 0 every hour, so the runs are evenly spaced only when it divides the hour.
      if (minutes === 0 || MINUTES_PER_HOUR % minutes !== 0) return null;
      return minutes === 1 ? "Every minute" : `Every ${minutes} minutes`;
    }

    const minuteOfHour = toNumberBelow(minute, MINUTES_PER_HOUR);
    return minuteOfHour === null ? null : `Every hour at minute ${minuteOfHour}`;
  }

  const minuteOfHour = toNumberBelow(minute, MINUTES_PER_HOUR);
  const hourOfDay = toNumberBelow(hour, HOURS_PER_DAY);
  if (minuteOfHour === null || hourOfDay === null) return null;

  return `Every day at ${toTwoDigits(hourOfDay)}:${toTwoDigits(minuteOfHour)} UTC`;
}
