import type { SectionSchema } from "@/entities/schema/domain/model/schema";

import { AccordionStyled, PropertyRow } from "./styled";

export const SectionDisplay = ({ section }: { section: SectionSchema }) => {
  return (
    <AccordionStyled
      title={section.label || section.name}
      kind={section.name}
      description={section.description}
    >
      <div>
        <PropertyRow title="Name" value={section.name} />
        <PropertyRow title="Label" value={section.label} />
        <PropertyRow title="Description" value={section.description} />
        <PropertyRow title="Order weight" value={section.order_weight} />
        <PropertyRow title="Collapsible" value={section.collapsible} />
        <PropertyRow title="Collapsed" value={section.collapsed} />
        <PropertyRow title="Inherited" value={section.inherited} />
      </div>
    </AccordionStyled>
  );
};
