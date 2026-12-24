import { type FilterNode, FilterNodeSchema } from "@/entities/nodes/filters/domain/model/filter";

/** Null when the value is not a node, which a hand-written URL can hold under any filter name. */
export function parseFilterNode(value: unknown): FilterNode | null {
  const result = FilterNodeSchema.safeParse(value);
  if (!result.success) return null;

  const { id, display_label } = result.data;
  return { id, display_label: display_label || id };
}
