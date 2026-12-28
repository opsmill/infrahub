import { DataViewer } from "@/shared/components/data-viewer/data-viewer";
import { DataViewerLinkButton } from "@/shared/components/data-viewer/data-viewer-action-button";
import { DataViewerCopyButton } from "@/shared/components/data-viewer/data-viewer-copy-button";
import { DataViewerDownloadButton } from "@/shared/components/data-viewer/data-viewer-download-button";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export function GraphqlQueryViewerCard({ query }: { query: string }) {
  const href = useAppHref();

  return (
    <DataViewer
      title="Query"
      data={query}
      contentType="application/graphql"
      actions={
        <>
          <DataViewerLinkButton href={href("/graphql", { query: { query } })}>
            GraphQL sandbox
          </DataViewerLinkButton>
          <DataViewerCopyButton data={query} />
          <DataViewerDownloadButton data={query} fileName="query.graphql" />
        </>
      }
    />
  );
}
