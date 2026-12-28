import { Navigate, useParams } from "react-router";

import ErrorScreen from "@/shared/components/errors/error-screen";
import Content from "@/shared/components/layout/content";

import { MENU_EXCLUDELIST } from "@/entities/navigation/domain/model/menu";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { GRAPHQL_QUERY_OBJECT } from "@/entities/nodes/object/domain/model/object-kinds";
import { GraphqlQueryDetails } from "@/entities/nodes/object/ui/CoreGraphQLQuery/graphql-query-details";
import { ObjectDetailsBody } from "@/entities/nodes/object/ui/object-details/object-details-body";
import { ObjectDetailsHeader } from "@/entities/nodes/object/ui/object-details/object-details-header";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { RequireObjectPermissions } from "@/entities/permission/ui/require-object-permissions";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

function ObjectDetailsPage() {
  const objectUrls = useObjectUrls();
  const href = useAppHref();

  const { objectKind, objectId } = useParams();
  const { schema } = useSchema(objectKind);

  if (!objectKind || !schema) {
    return <ErrorScreen message={`Schema ${objectKind} not found.`} />;
  }

  if (!objectId) {
    return <Navigate replace to={objectUrls.details(objectKind)} />;
  }

  if (MENU_EXCLUDELIST.includes(schema.kind!)) {
    return <Navigate replace to={href("/")} />;
  }

  return (
    <Content.Card className="grow">
      <RequireObjectPermissions
        objectKind={schema.kind!}
        objectId={objectId}
        loadingClassName="h-full"
      >
        {({ permission }) => (
          <>
            <ObjectDetailsHeader
              objectSchema={schema}
              objectId={objectId}
              permission={permission}
            />

            {objectKind === GRAPHQL_QUERY_OBJECT ? (
              <GraphqlQueryDetails graphqlQuerySchema={schema} graphqlQueryId={objectId} />
            ) : (
              <ObjectDetailsBody
                objectSchema={schema}
                objectId={objectId}
                permission={permission}
              />
            )}
          </>
        )}
      </RequireObjectPermissions>
    </Content.Card>
  );
}

export const Component = ObjectDetailsPage;
