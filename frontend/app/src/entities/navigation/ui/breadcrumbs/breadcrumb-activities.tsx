import { BreadcrumbItem, Breadcrumbs } from "@infrahub/ui";
import { useParams } from "react-router";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export function BreadcrumbActivities() {
  const href = useAppHref();
  const { activityId } = useParams();

  return (
    <Breadcrumbs data-testid="breadcrumb-activities">
      <BreadcrumbItem href={href("/activities")}>Activities</BreadcrumbItem>
      {activityId && (
        <BreadcrumbItem href={href(`/activities/${activityId}`)}>{activityId}</BreadcrumbItem>
      )}
    </Breadcrumbs>
  );
}
