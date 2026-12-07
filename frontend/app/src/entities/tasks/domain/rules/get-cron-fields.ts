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

/** The length of the longest value of each field, so that expressions shown one below the other can line up field by field. */
export function getCronFieldWidths(crons: string[]): number[] {
  return CRON_FIELD_NAMES.map((_, index) =>
    Math.max(1, ...crons.map((cron) => getCronFields(cron)?.[index]?.value.length ?? 0))
  );
}
