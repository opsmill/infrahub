import type { SectionSchema } from "@/entities/schema/domain/model/schema";
import { useScrollIntoViewWhenOpen } from "@/entities/schema/ui/hooks/use-scroll-into-view-when-open";

import { AccordionStyled, PropertyRow } from "./styled";

export const SectionDisplay = ({
  section,
  defaultOpen = false,
}: {
  section: SectionSchema;
  defaultOpen?: boolean;
}) => {
  const ref = useScrollIntoViewWhenOpen(defaultOpen);

  return (
    <AccordionStyled
      ref={ref}
      title={section.label || section.name}
      kind={section.name}
      description={section.description}
      defaultOpen={defaultOpen}
    >
      <div>
        <PropertyRow title="Name" value={section.name} />
        <PropertyRow title="Label" value={section.label} />
        <PropertyRow title="Description" value={section.description} />
        <PropertyRow title="Order weight" value={section.order_weight} />
        <PropertyRow title="Collapsible" value={section.collapsible} />
        <PropertyRow title="Collapsed" value={section.collapsed} />
        <PropertyRow title="Inherited" value={section.inherited} />
        <PropertyRow title="Builtin" value={section.builtin} />
      </div>
    </AccordionStyled>
  );
};
