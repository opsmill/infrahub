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
  ListPropertyRow,
  type ListType,
  listPropertiesOf,
  RelationshipRows,
  TitleWithConflict,
  valuePropertyOf,
} from "./shared";

type NodeHolderKind = Extract<Holder, { scope: "node" }>["kind"];

const METADATA_TITLES: Record<NodeHolderKind, string> = {
  owners: "owners",
  sources: "sources",
  target_owners: "owners given to object",
};

const GIVEN_SUFFIX = "__target_owners";

function listTypeOf(property: DiffProperty, holder: Holder | null): ListType {
  if (property.property_type === "HAS_SOURCE") return holder ? "sources" : "source";
  if (holder?.kind === "target_owners") return "given_owners";
  return "owners";
}

function subRowTitle(property: DiffProperty, holder: Holder | null) {
  if (property.property_type === "HAS_SOURCE") return "source";
  if (holder?.kind === "target_owners") return "owners given to object";
  return "owners";
}

type MetadataList = { kind: NodeHolderKind; property: DiffProperty };

function metadataListsOf(node: DiffNode): MetadataList[] {
  return node.attributes.flatMap((attribute) => {
    const holder = holderOf(attribute.name);
    if (holder?.scope !== "node") return [];
    return listPropertiesOf({ ...attribute, properties: changedPropertiesOf(attribute) }).map(
      (property) => ({ kind: holder.kind, property })
    );
  });
}

function MetadataRow({ list, node }: { list: MetadataList; node: DiffNode }) {
  return (
    <ListPropertyRow
      nested
      property={list.property}
      status={node.status}
      listType={listTypeOf(list.property, { scope: "node", kind: list.kind })}
      title={METADATA_TITLES[list.kind]}
    />
  );
}

function AttributeRows({
  attribute,
  given,
  node,
}: {
  attribute: DiffAttribute;
  given: DiffProperty[];
  node: DiffNode;
}) {
  const holder = holderOf(attribute.name);
  const lists = listPropertiesOf(attribute);
  const value = valuePropertyOf(attribute);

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
              title={subRowTitle(property, holder)}
            />
          ))}
          {given.map((property) => (
            <ListPropertyRow
              key={`given-${property.property_type}`}
              nested
              property={property}
              status={node.status}
              listType="given_owners"
              title="owners given to object"
            />
          ))}
        </div>
      )}
    </DiffRow>
  );
}

/** One row per changed attribute or relationship. */
function FieldRows({ node }: { node: DiffNode }) {
  const byName = new Map(node.attributes.map((attribute) => [attribute.name, attribute]));
  return (
    <>
      {node.attributes.map((attribute) => {
        const holder = holderOf(attribute.name);
        if (holder?.scope === "node") return null;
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

/** A node's rows: the object's own owners and sources in one "Object metadata" row, then one row per field. */
export function NodeRows({ node }: { node: DiffNode }) {
  const metadata = metadataListsOf(node);
  const hasConflicts = metadata.some(({ property }) => !!property.conflict);

  return (
    <>
      {metadata.length > 0 && (
        <DiffRow
          status={node.status}
          hasConflicts={hasConflicts}
          title={<TitleWithConflict conflict={hasConflicts} title="Object metadata" />}
          left={null}
          right={null}
        >
          <div className="divide-y border-t">
            {metadata.map((list) => (
              <MetadataRow
                key={`${list.kind}-${list.property.property_type}`}
                list={list}
                node={node}
              />
            ))}
          </div>
        </DiffRow>
      )}
      <FieldRows node={node} />
    </>
  );
}
