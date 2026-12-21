import type { components } from "@/shared/api/rest/types.generated";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { warnUnexpectedType } from "@/shared/utils/common";

import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { useScrollIntoViewWhenOpen } from "@/entities/schema/ui/hooks/use-scroll-into-view-when-open";

import { AccordionStyled, PropertyRow, SchemaKindDisplay, SectionLink } from "./styled";

export const RelationshipDisplay = ({
  relationship,
  onKindClick,
  onSectionClick,
  defaultOpen = false,
}: {
  relationship: RelationshipSchema;
  onKindClick?: (kind: string) => void;
  onSectionClick?: (sectionName: string) => void;
  defaultOpen?: boolean;
}) => {
  const ref = useScrollIntoViewWhenOpen(defaultOpen);

  const cardinalityLabel = relationship.cardinality
    ? getLabelForCardinality(relationship.cardinality)
    : null;

  const directionLabel = relationship.direction
    ? getLabelForDirection(relationship.direction)
    : null;

  return (
    <AccordionStyled
      ref={ref}
      title={relationship.label || relationship.name}
      kind={
        <>
          <span className="flex items-center gap-0.5">
            {cardinalityLabel} {directionLabel} {relationship.peer}
          </span>
          <Badge variant="blue" className="ml-1 px-1">
            {relationship.kind}
          </Badge>
        </>
      }
      description={relationship.description}
      isOptional={relationship.optional}
      defaultOpen={defaultOpen}
    >
      <div>
        <PropertyRow title="ID" value={relationship.id} />
        <PropertyRow title="Label" value={relationship.label} />
        <PropertyRow title="Name" value={relationship.name} />
      </div>

      <div>
        <PropertyRow
          title="Peer"
          value={<SchemaKindDisplay kinds={[relationship.peer]} onKindClick={onKindClick} />}
        />
        <PropertyRow title="Peer identifier" value={relationship.identifier} />
        <PropertyRow title="Common parent" value={relationship.common_parent} />
        <PropertyRow title="Cardinality" value={relationship.cardinality} />
        <PropertyRow title="Direction" value={relationship.direction} />
        <PropertyRow title="Kind" value={relationship.kind} />
        <PropertyRow title="Hierarchical" value={relationship.hierarchical} />
        <PropertyRow title="Inherited" value={relationship.inherited} />
        <PropertyRow title="On delete" value={relationship.on_delete} />
      </div>

      <div>
        <PropertyRow title="Branch" value={relationship.branch} />
        <PropertyRow title="Max count" value={relationship.max_count} />
        <PropertyRow title="Min count" value={relationship.min_count} />
        <PropertyRow title="Display" value={relationship.display} />
        <PropertyRow
          title="Section"
          value={<SectionLink sectionName={relationship.section} onSectionClick={onSectionClick} />}
        />
        <PropertyRow title="Order weight" value={relationship.order_weight} />
      </div>
    </AccordionStyled>
  );
};

function getLabelForCardinality(cardinality: components["schemas"]["RelationshipCardinality"]) {
  switch (cardinality) {
    case "many":
      return "N";
    case "one":
      return "1";
    default:
      warnUnexpectedType(cardinality);
      return "";
  }
}

function getLabelForDirection(direction: components["schemas"]["RelationshipDirection"]) {
  switch (direction) {
    case "bidirectional":
      return <Icon icon="mdi:arrow-left-right" />;
    case "inbound":
      return <Icon icon="mdi:arrow-left" />;
    case "outbound":
      return <Icon icon="mdi:arrow-right" />;
    default:
      warnUnexpectedType(direction);
      return "";
  }
}
