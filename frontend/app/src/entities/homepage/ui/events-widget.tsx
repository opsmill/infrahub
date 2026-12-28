import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";

import { HomeEvents } from "@/entities/events/ui/node-details-events-homepage";
import { HomeCard } from "@/entities/homepage/ui/home-card";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

interface EventsWidgetProps {
  className?: string;
}

export const EventsWidget = ({ className }: EventsWidgetProps) => {
  const href = useAppHref();
  return (
    <HomeCard className={className}>
      <HomeCard.Title>
        <Row>
          <Icon icon={"mdi:file-replace-outline"} /> Recent Activities
        </Row>

        <HomeCard.Link to={href("/activities")}>
          View all <Icon icon={"mdi:chevron-right"} />
        </HomeCard.Link>
      </HomeCard.Title>

      <HomeEvents />
    </HomeCard>
  );
};
