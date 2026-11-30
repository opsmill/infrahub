import {
  DiffNodeProperty,
  getNewValue,
  getPreviousValue,
} from "@/entities/diff/ui/node-diff/node-property";
import type { DiffAttribute, DiffNode, DiffProperty } from "@/entities/diff/ui/node-diff/types";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

import {
  type Holder,
  holderOf,
  holderTitle,
  ListPropertyRow,
  type ListType,
  listPropertiesOf,
  TitleWithConflict,
  useNodeWords,
  valuePropertyOf,
} from "./shared";

function listTypeOf(property: DiffProperty, holder: Holder | null): ListType {
  if (property.property_type === "HAS_SOURCE") return "sources";
  if (holder?.kind === "target_owners") return "given_owners";
  return "owners";
}

function AttributeRows({ attribute, node }: { attribute: DiffAttribute; node: DiffNode }) {
  const words = useNodeWords(node.kind);
  const holder = holderOf(attribute.name);
  const lists = listPropertiesOf(attribute);
  const value = valuePropertyOf(attribute);

  if (holder || !value) {
    return lists.map((property) => (
      <ListPropertyRow
        key={property.property_type}
        property={property}
        status={node.status}
        listType={listTypeOf(property, holder)}
        title={holder ? holderTitle(holder, words) : `${attribute.name} owners`}
      />
    ));
  }

  return (
    <DiffRow
      status={node.status}
      hasConflicts={attribute.contains_conflict}
      title={<TitleWithConflict title={attribute.name} />}
      left={getPreviousValue(value)}
      right={getNewValue(value)}
    >
      <div className="divide-y border-t">
        <DiffNodeProperty property={value} status={node.status} />
        {lists.map((property) => (
          <ListPropertyRow
            key={property.property_type}
            nested
            property={property}
            status={node.status}
            listType={listTypeOf(property, holder)}
            title={property.property_type === "HAS_SOURCE" ? "sources" : "owners"}
          />
        ))}
      </div>
    </DiffRow>
  );
}

export function NodeRows({ node }: { node: DiffNode }) {
  return node.attributes.map((attribute) => (
    <AttributeRows key={attribute.name} attribute={attribute} node={node} />
  ));
}
