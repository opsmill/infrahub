import {
  DiffNodeProperty,
  getNewValue,
  getPreviousValue,
} from "@/entities/diff/ui/node-diff/node-property";
import type { DiffAttribute, DiffNode, DiffProperty } from "@/entities/diff/ui/node-diff/types";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

import {
  changedPropertiesOf,
  type Holder,
  holderOf,
  holderTitle,
  ListPropertyRow,
  type ListType,
  listPropertiesOf,
  RelationshipRows,
  TitleWithConflict,
  useNodeWords,
  valuePropertyOf,
} from "./shared";

function listTypeOf(property: DiffProperty, holder: Holder | null): ListType {
  if (property.property_type === "HAS_SOURCE") return holder ? "sources" : "source";
  if (holder?.kind === "target_owners") return "given_owners";
  return "owners";
}

function subRowTitle(property: DiffProperty, holder: Holder | null, words: { target: string }) {
  if (property.property_type === "HAS_SOURCE") return "source";
  if (holder) return holderTitle(holder, words);
  return "owners";
}

const GIVEN_SUFFIX = "__target_owners";

function AttributeRows({
  attribute,
  given,
  node,
}: {
  attribute: DiffAttribute;
  given: DiffProperty[];
  node: DiffNode;
}) {
  const words = useNodeWords(node.kind);
  const holder = holderOf(attribute.name);
  const lists = listPropertiesOf(attribute);
  const value = valuePropertyOf(attribute);

  if (holder?.scope === "node") {
    return lists.map((property) => (
      <ListPropertyRow
        key={property.property_type}
        property={property}
        status={node.status}
        listType={listTypeOf(property, holder)}
        title={holderTitle(holder, words)}
      />
    ));
  }

  return (
    <DiffRow
      status={node.status}
      hasConflicts={attribute.contains_conflict}
      title={
        <TitleWithConflict
          conflict={attribute.contains_conflict}
          title={holder?.scope === "field" ? holder.field : attribute.name}
        />
      }
      left={value ? getPreviousValue(value) : null}
      right={value ? getNewValue(value) : null}
    >
      {lists.length + given.length > 0 && (
        <div className="divide-y border-t">
          {value && <DiffNodeProperty property={value} status={node.status} />}
          {lists.map((property) => (
            <ListPropertyRow
              key={property.property_type}
              nested
              property={property}
              status={node.status}
              listType={listTypeOf(property, holder)}
              title={subRowTitle(property, holder, words)}
            />
          ))}
          {given.map((property) => (
            <ListPropertyRow
              key={`given-${property.property_type}`}
              nested
              property={property}
              status={node.status}
              listType="given_owners"
              title={`owners given to ${words.target}`}
            />
          ))}
        </div>
      )}
    </DiffRow>
  );
}

/** A node's rows: values, owners and sources as separate rows, and owners named with where they come from. */
export function NodeRows({ node }: { node: DiffNode }) {
  const byName = new Map(node.attributes.map((attribute) => [attribute.name, attribute]));
  return (
    <>
      {node.attributes.map((attribute) => {
        const holder = holderOf(attribute.name);
        // The owners a field gives sit in the row of that field when the diff has one.
        if (
          holder?.scope === "field" &&
          holder.kind === "target_owners" &&
          byName.has(holder.field)
        )
          return null;
        const properties = changedPropertiesOf(attribute);
        const givenAttribute = byName.get(`${attribute.name}${GIVEN_SUFFIX}`);
        const given = givenAttribute ? changedPropertiesOf(givenAttribute) : [];
        if (!properties.length && !given.length) return null;
        return (
          <AttributeRows
            key={attribute.name}
            attribute={{ ...attribute, properties }}
            given={given}
            node={node}
          />
        );
      })}
      <RelationshipRows node={node} />
    </>
  );
}
