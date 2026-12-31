import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";

import { useIpamHref } from "@/entities/ipam/ip-namespaces/ui/routing/ipam-urls";
import { RelationshipMetadataTab } from "@/entities/nodes/object/ui/metadata/relationship-metadata-tab";
import { useGetRelationshipCount } from "@/entities/nodes/relationships/ui/queries/get-relationship-count.query";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { getSchemaIcon } from "@/entities/schema/domain/rules/get-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export interface ObjectDetailsTabProps {
  parentKind: string;
  parentId: string;
  relationship: RelationshipSchema;
  to?: string;
}

export function ObjectDetailsTab({
  parentKind,
  parentId,
  relationship,
  to,
}: ObjectDetailsTabProps) {
  const ipamHref = useIpamHref();

  const { data: relationshipCount } = useGetRelationshipCount({
    objectKind: parentKind,
    objectId: parentId,
    relationshipName: relationship.name,
  });
  const { schema } = useSchema(relationship.peer);
  const label = getRelationshipLabel(relationship, schema);

  return (
    <RelationshipMetadataTab
      objectKind={parentKind}
      objectId={parentId}
      relationshipSchema={relationship}
      to={to ?? ipamHref(relationship.name)}
      label={label}
      badge={
        <Badge variant="blue" className="rounded-full font-normal">
          {relationshipCount}
        </Badge>
      }
    >
      <Icon icon={getSchemaIcon(schema)} />
      {label}
    </RelationshipMetadataTab>
  );
}
