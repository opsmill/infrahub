import React from "react";
import { Link, type LinkProps } from "react-router";

import { Row, type RowProps } from "@/shared/components/container";
import { classNames, sortByOrderWeight } from "@/shared/utils/common";

import { getPrefixAttributesVisibleInListView } from "@/entities/ipam/ip-prefixes/domain/rules/get-prefix-attributes-visible-in-list-view";
import type {
  NodeAttribute,
  NodeCore,
  NodeObject,
  NodeRelationshipMany,
  NodeRelationshipOne,
} from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { getRelationshipsVisibleInListView } from "@/entities/nodes/object/domain/rules/get-relationships-visible-in-list-view";
import { NodeMetadataPopover } from "@/entities/nodes/object/ui/metadata/node-metadata-popover";
import { DetailsButtons } from "@/entities/nodes/object/ui/object-details/action-buttons/details-buttons";
import { ObjectDetailsMenu } from "@/entities/nodes/object/ui/object-details/object-details-menu";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import type { Permission } from "@/entities/permission/domain/model/permission";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";

interface IpPrefixDetailsHeaderProps extends RowProps {
  ipPrefixSchema: ModelSchema;
  ipPrefixNode: NodeObject;
  permission: Permission;
}

export function IpamDetailsHeader({
  ipPrefixNode,
  ipPrefixSchema,
  permission,
  className,
  ...props
}: IpPrefixDetailsHeaderProps) {
  const attributesVisible = getPrefixAttributesVisibleInListView(
    ipPrefixSchema.attributes ?? []
  ).filter((rel) => rel.name !== "address");
  const relationshipsVisible = getRelationshipsVisibleInListView(
    ipPrefixSchema.relationships ?? []
  ).filter((rel) => rel.name !== "parent");

  const orderedFields: Array<AttributeSchema | RelationshipSchema> = sortByOrderWeight([
    ...attributesVisible,
    ...relationshipsVisible,
  ]);

  return (
    <Row className={classNames("relative", className)} {...props}>
      <h2 className="text-lg font-semibold whitespace-nowrap">{getNodeLabel(ipPrefixNode)}</h2>

      <NodeMetadataPopover objectId={ipPrefixNode.id} objectKind={ipPrefixNode.__typename} />

      {/* biome-ignore lint/nursery/noTailwindArbitraryValue: no-utility: Tailwind has no mask-image utility; the fade length is local to this header */}
      <Row className="grow gap-2.5 overflow-hidden [mask-image:linear-gradient(to_right,black_calc(100%-10rem),transparent)]">
        {orderedFields.map((field, index) => {
          let displayValue: React.ReactNode = "-";

          if (isRelationshipSchema(field)) {
            if (field.cardinality === "many") {
              const relData = ipPrefixNode[field.name] as NodeRelationshipMany | undefined;
              if (relData && relData.edges?.length > 0) {
                displayValue = relData.edges.map(({ node }, index) =>
                  node ? (
                    <>
                      {index > 0 && ", "}
                      <RelationshipDisplay key={node.id} node={node} />
                    </>
                  ) : null
                );
              }
            } else {
              const relData = ipPrefixNode[field.name] as NodeRelationshipOne | undefined;
              displayValue = relData?.node ? <RelationshipDisplay node={relData.node} /> : "-";
            }
          } else {
            const attributeData = ipPrefixNode[field.name] as NodeAttribute | undefined;
            const attributeValue = attributeData?.value?.toString();
            displayValue =
              attributeValue && field.name === "utilization"
                ? `${attributeValue}%`
                : (attributeValue ?? "-");
          }

          return (
            <React.Fragment key={field.name}>
              {index > 0 && <Divider />}
              <Group>
                <Title>{field.label}</Title>
                <Value>{displayValue}</Value>
              </Group>
            </React.Fragment>
          );
        })}
      </Row>

      <DetailsButtons
        schema={ipPrefixSchema}
        objectDetailsData={ipPrefixNode}
        permission={permission}
        className="ml-auto"
      />

      <ObjectDetailsMenu
        objectSchema={ipPrefixSchema}
        objectData={ipPrefixNode}
        permission={permission}
      />
    </Row>
  );
}

const Divider = () => <div className="h-5 w-px shrink-0 bg-border" />;

const Group = ({ className, children, ...props }: React.HTMLProps<HTMLDivElement>) => (
  <div className={classNames("text-xs not-last:max-w-50", className)} {...props}>
    {children}
  </div>
);

const Title = ({ className, children, ...props }: React.HTMLProps<HTMLDivElement>) => (
  <div className={classNames("text-custom-blue-800 truncate", className)} {...props}>
    {children}
  </div>
);

const Value = ({ className, children, ...props }: React.HTMLProps<HTMLDivElement>) => (
  <div className={classNames("truncate font-medium text-foreground-muted", className)} {...props}>
    {children}
  </div>
);

interface RelationshipDisplayProps extends Omit<LinkProps, "to"> {
  node: NodeCore;
}

function RelationshipDisplay({ className, node, ...props }: RelationshipDisplayProps) {
  const objectUrls = useObjectUrls();
  return (
    <Link
      to={objectUrls.details(node.__typename, node.id)}
      className={classNames("inline-flex underline decoration-dotted", className)}
      {...props}
    >
      {getNodeLabel(node)}
    </Link>
  );
}
