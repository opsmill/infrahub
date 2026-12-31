import { atom, useAtomValue } from "jotai";
import { jsonToGraphQLQuery } from "json-to-graphql-query";

import { nodeCoreFragment } from "@/shared/api/graphql/fragments";
import { INFRAHUB_DOC_LOCAL } from "@/shared/config/config";
import { QSP } from "@/shared/config/qsp";
import { type AppHrefOptions, useAppHref } from "@/shared/routing/use-app-href";

import { useSourceBranch } from "@/entities/branches/ui/queries/source-branch.query";
import { IP_ADDRESS_GENERIC } from "@/entities/ipam/ip-addresses/domain/model/ip-address";
import { IP_NAMESPACE_GENERIC } from "@/entities/ipam/ip-namespaces/domain/model/ip-namespace";
import { useIpamHref } from "@/entities/ipam/ip-namespaces/ui/routing/ipam-urls";
import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import { getProposedChangePath } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { RESOURCE_GENERIC_KIND } from "@/entities/resource-manager/domain/model/pool";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";
import {
  genericSchemasAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";
import { TASK_LIST_PATH } from "@/entities/tasks/ui/routing/task-urls";

const schemasByKindAtom = atom((get) => {
  const schemas = [
    ...get(templateSchemasAtom),
    ...get(profileSchemasAtom),
    ...get(genericSchemasAtom),
    ...get(nodeSchemasAtom),
  ];
  return new Map(schemas.map((schema) => [schema.kind, schema]));
});

interface ObjectDetailsOptions extends AppHrefOptions {
  tab?: string;
}

export function useSourceObjectUrls(sourceBranch?: string | null) {
  const { urlBranch, labelBranch } = useSourceBranch(sourceBranch);
  const urls = useObjectUrlsForBranch(urlBranch);
  return { ...urls, labelBranch };
}

export function useObjectUrls() {
  return useObjectUrlsForBranch();
}

function useObjectUrlsForBranch(sourceBranch?: string | null) {
  const href = useAppHref();
  const ipamHref = useIpamHref();
  const schemas = useAtomValue(schemasByKindAtom);

  function details(
    objectKind: string,
    objectId?: string,
    { tab, ...options }: ObjectDetailsOptions = {}
  ) {
    const schema = schemas.get(objectKind);
    const suffix = tab ? `/${tab}` : "";
    const objectPath = objectId ? `/${objectKind}/${objectId}${suffix}` : `/${objectKind}`;
    if (options.branch === undefined && schema?.branch !== "agnostic") {
      options.branch = sourceBranch;
    }

    if (schema && isOfKind(IP_PREFIX_GENERIC, schema)) {
      return ipamHref(objectId ? `/ipam${objectPath}` : "/ipam", options);
    }

    if (schema && isOfKind(IP_ADDRESS_GENERIC, schema)) {
      return ipamHref(objectId ? `/ipam${objectPath}` : "/ipam/ip_addresses", options);
    }

    if (schema && isOfKind(IP_NAMESPACE_GENERIC, schema)) {
      return ipamHref(objectId ? `/ipam/namespaces${objectPath}` : "/ipam/namespaces", options);
    }

    if (schema && isOfKind(RESOURCE_GENERIC_KIND, schema)) {
      return ipamHref(
        objectId ? `/resource-manager/${objectId}${suffix}` : "/resource-manager/",
        options
      );
    }

    if (schema && isOfKind(PROPOSED_CHANGE_OBJECT, schema)) {
      return href(getProposedChangePath(objectId, tab), options);
    }

    return href(`/objects${objectPath}`, options);
  }

  function convert(objectKind: string, objectId: string) {
    return href(`/objects/${objectKind}/${objectId}/convert`);
  }

  function tasks(objectId: string) {
    return href(TASK_LIST_PATH, {
      query: { [QSP.FILTER]: JSON.stringify([{ name: "node__value", value: objectId }]) },
    });
  }

  function graphqlSandbox(objectKind: string, objectId: string) {
    const query = jsonToGraphQLQuery(
      {
        query: {
          [objectKind]: {
            __args: { ids: [objectId] },
            edges: { node: nodeCoreFragment },
          },
        },
      },
      { pretty: true }
    );
    return href("/graphql", { query: { query } });
  }

  return { details, convert, tasks, graphqlSandbox };
}

export function getObjectDetailsTabSegment(pathname: string, objectId: string) {
  const segments = pathname.split("/");
  const segment = segments[segments.indexOf(objectId) + 1];
  // The convert form is a sibling route of the object, not one of its tabs.
  return segment && segment !== "convert" ? segment : undefined;
}

export function getDocumentationUrl(documentation: string) {
  return documentation.startsWith("http") ? documentation : `${INFRAHUB_DOC_LOCAL}${documentation}`;
}
