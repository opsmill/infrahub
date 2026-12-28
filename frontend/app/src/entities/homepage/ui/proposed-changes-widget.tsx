import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";

import { HomeCard } from "@/entities/homepage/ui/home-card";
import { ObjectTableProvider } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import { ProposedChangesTableHomepage } from "@/entities/proposed-changes/ui/proposed-changes-table-homepage";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface ProposedChangesWidgetProps {
  className?: string;
}

export const ProposedChangesWidget = ({ className }: ProposedChangesWidgetProps) => {
  const proposedChangeUrls = useProposedChangeUrls();
  const { schema: proposedChangeSchema } = useSchema(PROPOSED_CHANGE_OBJECT, {
    throwIfNotFound: true,
  });

  return (
    <HomeCard className={className}>
      <HomeCard.Title>
        <Row>
          <Icon icon={"mdi:file-replace-outline"} /> Open Proposed changes
        </Row>

        <HomeCard.Link to={proposedChangeUrls.list()}>
          View all <Icon icon={"mdi:chevron-right"} />
        </HomeCard.Link>
      </HomeCard.Title>

      <ObjectTableProvider schema={proposedChangeSchema}>
        <ProposedChangesTableHomepage schema={proposedChangeSchema} />
      </ObjectTableProvider>
    </HomeCard>
  );
};
