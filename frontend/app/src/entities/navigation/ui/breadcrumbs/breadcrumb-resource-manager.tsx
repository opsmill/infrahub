import {
  Autocomplete,
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbItemError,
  BreadcrumbItemLoading,
  Breadcrumbs,
  Button,
  ListBox,
  ListBoxItem,
  MenuTrigger,
  Popover,
  PopoverDialog,
} from "@infrahub/ui";
import { ChevronsUpDownIcon } from "lucide-react";
import { Link, useParams } from "react-router";

import { Col, Row } from "@/shared/components/container";

import { BreadcrumbObjectDetails } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-object-details";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { RESOURCE_GENERIC_KIND } from "@/entities/resource-manager/domain/model/pool";
import { useGetIpPoolUtilization } from "@/entities/resource-manager/ui/queries/get-ip-pool-utilization.query";
import { useIpPoolUrls } from "@/entities/resource-manager/ui/routing/ip-pool-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export function BreadcrumbResourceManager() {
  const href = useAppHref();
  const { resourcePoolId, resourceId } = useParams();
  const { schema } = useSchema(RESOURCE_GENERIC_KIND, { throwIfNotFound: true });

  return (
    <Breadcrumbs data-testid="breadcrumb-resource-manager">
      <BreadcrumbItem href={href("/resource-manager")}>Resource manager</BreadcrumbItem>
      {resourcePoolId && (
        <BreadcrumbObjectDetails
          objectSchema={schema}
          objectId={resourcePoolId}
          autocompleteObjectKind={RESOURCE_GENERIC_KIND}
        />
      )}
      {resourceId && resourcePoolId && (
        <ResourceSelector resourceId={resourceId} resourcePoolId={resourcePoolId} />
      )}
    </Breadcrumbs>
  );
}

function ResourceSelector({
  resourceId,
  resourcePoolId,
}: {
  resourceId: string;
  resourcePoolId: string;
}) {
  const poolUrls = useIpPoolUrls();
  // selecting a resource prefix must reuse the cached usage rather than request it again
  const { data, isPending, error } = useGetIpPoolUtilization(resourcePoolId, {
    refetchOnMount: false,
  });

  if (isPending) {
    return <BreadcrumbItemLoading />;
  }

  if (error && !data) {
    return <BreadcrumbItemError error={error} />;
  }

  const currentResource = data.resources.find((resource) => resource.id === resourceId);

  if (!currentResource) return null;

  return (
    <Breadcrumb>
      <Row className="items-end gap-0.5 pr-1 pl-2">
        <Col className="gap-0 py-0.5">
          <div className="truncate text-xs leading-3.5 text-foreground-muted">Resources</div>

          <Link
            to={poolUrls.resource(resourcePoolId, resourceId)}
            className="truncate text-sm leading-4 font-medium hover:underline"
          >
            {currentResource.display_label}
          </Link>
        </Col>

        <MenuTrigger>
          <Button variant="ghost" className="size-5 p-0" aria-label="Select a different resource">
            <ChevronsUpDownIcon className="size-3.5" />
          </Button>

          <Popover>
            <PopoverDialog>
              {({ close }) => (
                <Autocomplete>
                  <ListBox virtualized items={data.resources} onAction={close}>
                    {(resource) => (
                      <ListBoxItem
                        textValue={resource.display_label}
                        href={poolUrls.resource(resourcePoolId, resource.id)}
                      >
                        <span className="truncate" title={resource.display_label}>
                          {resource.display_label}
                        </span>
                      </ListBoxItem>
                    )}
                  </ListBox>
                </Autocomplete>
              )}
            </PopoverDialog>
          </Popover>
        </MenuTrigger>
      </Row>
    </Breadcrumb>
  );
}
