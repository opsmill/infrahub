import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import type { ContextParams } from "@/shared/api/types";

import { nodePermissionsFragment } from "@/entities/permission/api/node-permissions-fragment";
import type {
  NodePermissionData,
  PermissionData,
} from "@/entities/permission/domain/model/permission";

export type GetPermissionsFromApiParams = ContextParams & { kind: string; objectId?: string };

type GetPermissionsResponse = Record<
  string,
  | {
      permissions: { edges: Array<{ node: PermissionData }> };
      edges?: Array<{ node_metadata: { permissions: NodePermissionData | null } | null }>;
    }
  | undefined
>;

const kindPermissionsFragment = {
  permissions: {
    edges: {
      node: {
        kind: true,
        view: true,
        create: true,
        update: true,
        delete: true,
      },
    },
  },
};

const nodePermissionsSelection = {
  edges: {
    node_metadata: {
      permissions: nodePermissionsFragment,
    },
  },
};

const getKindPermissionsQuery = (kind: string) =>
  jsonToGraphQLQuery({
    query: {
      __name: `getObjectPermissions_${kind}`,
      [kind]: kindPermissionsFragment,
    },
  });

const getNodePermissionsQuery = (kind: string) =>
  jsonToGraphQLQuery({
    query: {
      __name: `getNodePermissions_${kind}`,
      __variables: { ids: "[ID]" },
      [kind]: {
        __args: { ids: new VariableType("ids") },
        ...kindPermissionsFragment,
        ...nodePermissionsSelection,
      },
    },
  });

export const getPermissionsFromApi = ({
  kind,
  objectId,
  branchName,
  atDate,
}: GetPermissionsFromApiParams) => {
  if (!objectId) {
    return graphqlClient.query<GetPermissionsResponse>({
      query: graphql(getKindPermissionsQuery(kind)),
      context: { branch: branchName, date: atDate },
    });
  }

  return graphqlClient.query<GetPermissionsResponse>({
    query: graphql(getNodePermissionsQuery(kind)),
    variables: { ids: [objectId] },
    context: { branch: branchName, date: atDate },
  });
};
