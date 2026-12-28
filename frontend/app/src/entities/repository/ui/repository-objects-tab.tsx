import { Spinner } from "@infrahub/ui";

import { Badge } from "@/shared/components/ui/badge";
import { LinkTab } from "@/shared/components/ui/link";

import { GROUP_MEMBERS_RELATIONSHIP } from "@/entities/groups/domain/model/group";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { useGetRelationshipCount } from "@/entities/nodes/relationships/ui/queries/get-relationship-count.query";
import {
  REPOSITORY_GROUP,
  REPOSITORY_OBJECTS_TAB,
} from "@/entities/repository/domain/model/repository";

export interface RepositoryObjectsTabProps {
  objectKind: string;
  objectId: string;
}

export function RepositoryObjectsTab({ objectKind, objectId }: RepositoryObjectsTabProps) {
  const objectUrls = useObjectUrls();

  const { isPending, data: objectsCount } = useGetRelationshipCount({
    objectId,
    objectKind: REPOSITORY_GROUP,
    relationshipName: GROUP_MEMBERS_RELATIONSHIP,
    queryFilter: "repository__ids",
  });

  return (
    <LinkTab
      to={objectUrls.details(objectKind, objectId, { tab: REPOSITORY_OBJECTS_TAB })}
      scrollIntoViewOnActive
    >
      Objects
      {isPending && <Spinner />}
      {!isPending && <Badge className="rounded-full font-medium text-subtle">{objectsCount}</Badge>}
    </LinkTab>
  );
}
