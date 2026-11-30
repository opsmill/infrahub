import { DiffNodeAttribute } from "@/entities/diff/ui/node-diff/node-attribute";
import { getNewValue, getPreviousValue } from "@/entities/diff/ui/node-diff/node-property";
import type { DiffNode, DiffProperty } from "@/entities/diff/ui/node-diff/types";

/** Today's rows, unchanged: the attribute mapping of the production diff node card. */
export function CurrentRows({ node }: { node: DiffNode }) {
  return node.attributes.map((attribute: any) => {
    const valueProperty = attribute.properties.find(
      ({ property_type }: DiffProperty) => property_type === "HAS_VALUE"
    );
    return (
      <DiffNodeAttribute
        key={attribute.name}
        attribute={attribute}
        status={node.status}
        previousValue={
          getPreviousValue({ ...valueProperty, conflict: attribute.conflict }) as string
        }
        newValue={getNewValue({ ...valueProperty, conflict: attribute.conflict }) as string}
      />
    );
  });
}
