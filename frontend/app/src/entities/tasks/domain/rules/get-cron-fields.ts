const CRON_FIELD_NAMES = ["minute", "hour", "day of month", "month", "day of week"] as const;

type CronFieldName = (typeof CRON_FIELD_NAMES)[number];

export interface CronField {
  name: CronFieldName;
  value: string;
}

/** The fields of a five-field cron expression, or null for any other expression. */
export function getCronFields(cron: string): CronField[] | null {
  const values = cron.trim().split(/\s+/);
  if (values.length !== CRON_FIELD_NAMES.length) return null;

  return CRON_FIELD_NAMES.map((name, index) => ({ name, value: values[index] ?? "" }));
}

/** The length of the longest field value, so that every field of every expression can take the same width. */
export function getCronFieldWidth(crons: string[]): number {
  const lengths = crons.flatMap(
    (cron) => getCronFields(cron)?.map((field) => field.value.length) ?? []
  );
  return Math.max(1, ...lengths);
}
