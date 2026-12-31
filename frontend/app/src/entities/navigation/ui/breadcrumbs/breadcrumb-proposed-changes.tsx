import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbItemError,
  BreadcrumbItemLoading,
  Breadcrumbs,
  MenuTrigger,
  Popover,
} from "@infrahub/ui";
import { keepPreviousData } from "@tanstack/react-query";
import { useLocation, useParams } from "react-router";

import { BreadcrumbSelectorTrigger } from "@/entities/navigation/ui/breadcrumbs/items/breadcrumb-selector-trigger";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { ObjectAutocomplete } from "@/entities/nodes/object/ui/object-autocomplete";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export function BreadcrumbProposedChanges() {
  const proposedChangeUrls = useProposedChangeUrls();
  const { proposedChangeId } = useParams();
  const { pathname } = useLocation();
  const isNewPage = pathname.endsWith("/new");

  return (
    <Breadcrumbs data-testid="breadcrumb-proposed-changes">
      <BreadcrumbItem href={proposedChangeUrls.list()}>Proposed changes</BreadcrumbItem>
      {isNewPage && <BreadcrumbItem href={proposedChangeUrls.create()}>new</BreadcrumbItem>}
      {proposedChangeId && <BreadcrumbProposedChangeSelector proposedChangeId={proposedChangeId} />}
    </Breadcrumbs>
  );
}

function BreadcrumbProposedChangeSelector({ proposedChangeId }: { proposedChangeId: string }) {
  const proposedChangeUrls = useProposedChangeUrls();
  const { schema } = useSchema(PROPOSED_CHANGE_OBJECT);
  const { data, isPending, error } = useGetObject(
    {
      objectSchema: schema!,
      objectId: proposedChangeId,
    },
    {
      placeholderData: keepPreviousData,
      enabled: !!schema,
    }
  );

  if (isPending || !schema) {
    return <BreadcrumbItemLoading />;
  }

  if (error) {
    return <BreadcrumbItemError error={error} />;
  }

  return (
    <Breadcrumb>
      <MenuTrigger>
        <BreadcrumbSelectorTrigger>{getNodeLabel(data)}</BreadcrumbSelectorTrigger>

        <Popover>
          <ObjectAutocomplete
            className="max-h-58"
            objectKind={PROPOSED_CHANGE_OBJECT}
            getItemHref={(item) => proposedChangeUrls.details(item.id)}
          />
        </Popover>
      </MenuTrigger>
    </Breadcrumb>
  );
}
