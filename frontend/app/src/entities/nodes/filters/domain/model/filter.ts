import * as z from "zod";

// A URL query-string filter. `name` is a plain string: schema filters use
// `field__operator`, plus control names like "order" and entity-specific
// availability filters — validating those shapes is the caller's job, not the
// generic filter primitive's.
export const FilterSchema = z.array(
  z.object({
    name: z.string(),
    value: z.any(),
  })
);

export type Filter = z.infer<typeof FilterSchema>[number];

/** Full-text "search any field" filter name. */
export const SEARCH_ANY_FILTER = "any__value";

export const FilterNodeSchema = z.object({
  id: z.string().min(1),
  display_label: z.string().nullish(),
});

/** A node kept as a filter value: the request takes its id and the filter tag shows its label. */
export type FilterNode = { id: string; display_label: string };
