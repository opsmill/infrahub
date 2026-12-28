import { ScrollArea } from "@infrahub/ui";
import { Collection, ListBox, ListBoxLoadMoreItem } from "react-aria-components";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { EmptyHomeCard } from "@/entities/homepage/ui/empty-home-card";
import { type GitRepositoryData, GitRepositoryItem } from "@/entities/homepage/ui/git-repository";
import { HomeCard } from "@/entities/homepage/ui/home-card";
import { useObjects } from "@/entities/nodes/object/ui/queries/get-objects.query";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import {
  GENERIC_REPOSITORY_KIND,
  REPOSITORY_SYNC_STATUS_ATTRIBUTE_NAME,
} from "@/entities/repository/domain/model/repository";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface GitRepositoriesWidgetProps {
  className?: string;
}

export function GitRepositoriesWidget({ className }: GitRepositoriesWidgetProps) {
  const objectUrls = useObjectUrls();
  return (
    <HomeCard className={className}>
      <HomeCard.Title>
        <Row>
          <Icon icon={"mdi:git"} /> Git repositories
        </Row>

        <HomeCard.Link to={objectUrls.details(GENERIC_REPOSITORY_KIND)}>
          View all <Icon icon={"mdi:chevron-right"} />
        </HomeCard.Link>
      </HomeCard.Title>

      <GitRepositoriesWidgetContent />
    </HomeCard>
  );
}

export function GitRepositoriesWidgetContent() {
  const { schema } = useSchema(GENERIC_REPOSITORY_KIND);

  const { data, error, fetchNextPage, hasNextPage, isPending, isFetchingNextPage } = useObjects({
    schema: schema!,
    getAttributesVisible: (attributes) => {
      return attributes.filter(({ name }) => {
        return name === REPOSITORY_SYNC_STATUS_ATTRIBUTE_NAME;
      });
    },
    getRelationshipsVisible: () => [],
  });

  if (isPending) {
    return <LoadingIndicator className="h-full" />;
  }

  if (error) {
    return <ErrorScreen message={error.message} />;
  }

  const flatData = data?.pages?.flat() ?? [];

  if (flatData.length === 0) {
    return (
      <EmptyHomeCard
        title="No git repository connected"
        subtitle="Connect a Git repo to sync changes."
      />
    );
  }

  return (
    <ScrollArea>
      <ListBox aria-label="Git repositories list">
        <Collection items={flatData as GitRepositoryData[]}>
          {(repository) => <GitRepositoryItem repository={repository} />}
        </Collection>

        {hasNextPage && (
          <ListBoxLoadMoreItem isLoading={isFetchingNextPage} onLoadMore={fetchNextPage}>
            <LoadingIndicator />
          </ListBoxLoadMoreItem>
        )}
      </ListBox>
    </ScrollArea>
  );
}
