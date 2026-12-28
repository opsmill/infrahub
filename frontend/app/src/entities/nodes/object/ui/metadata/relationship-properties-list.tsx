import { PropertyList } from "@/shared/components/table/property-list";
import { Link } from "@/shared/components/ui/link";
import { useFormatDate } from "@/shared/context/date-preferences-context";

import type { NodeCore, NodeRelationshipMetadata } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import {
  ProfileBadge,
  TemplateBadge,
} from "@/entities/nodes/object/ui/metadata/profile-template-badges";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export function RelationshipPropertiesList({
  properties,
}: {
  properties: NodeRelationshipMetadata;
}) {
  const objectUrls = useObjectUrls();

  const { source, owner, updated_at: updatedAt } = properties;
  const { formatDate } = useFormatDate();

  const items = [
    {
      name: "Source",
      value: <SourceValue source={source} />,
    },
    {
      name: "Updated at",
      value: updatedAt ? formatDate(updatedAt, "datetime") : "-",
    },
    {
      name: "Update time",
      value: updatedAt ? formatDate(updatedAt, "relative") : "-",
    },
    {
      name: "Owner",
      value: owner ? (
        <Link to={objectUrls.details(owner.__typename, owner.id)}>{getNodeLabel(owner)}</Link>
      ) : (
        "-"
      ),
    },
  ];

  return (
    <PropertyList
      onClick={(event) => event.stopPropagation()}
      properties={items}
      className="w-full"
      valueClassName="text-right"
    />
  );
}

function SourceValue({ source }: { source: NodeCore | null }) {
  const objectUrls = useObjectUrls();

  const { isProfile, isTemplate } = useSchema(source?.__typename);

  if (!source) return "-";
  if (isProfile) return <ProfileBadge node={source} />;
  if (isTemplate) return <TemplateBadge node={source} />;

  return <Link to={objectUrls.details(source.__typename, source.id)}>{getNodeLabel(source)}</Link>;
}
