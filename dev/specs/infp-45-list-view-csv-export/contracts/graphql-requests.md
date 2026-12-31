# Contract: GraphQL Requests

The feature uses existing GraphQL fields only. The GraphQL schema does not change.

Every request runs on the current branch and at the export's fixed moment. The URL is `/graphql/<branch>?at=<ISO 8601>`, built by `shared/api/graphql/client.ts::createGraphqlClient` from the request context's `branch` and `date`.

## 1. Count (existing)

`entities/nodes/object/domain/use-cases/get-objects-count.ts::getObjectsCount`, called with the export's filters and `atDate`:

```graphql
query {
  <Kind>(<filters>) {
    count
  }
}
```

`<filters>` is built by `shared/api/graphql/utils.ts::addFiltersToRequest` from the base filters plus the user's filters, without `include_available`. For the selection export, the count also takes `ids: [<selected ids>]`.

## 2. One page of nodes (new query shape, existing fields)

`entities/nodes/object/api/get-objects-for-export-from-api.ts::getObjectsForExportFromApi` builds the query at runtime with `json-to-graphql-query`. It is called once per page with `offset` = 0, `EXPORT_PAGE_SIZE`, 2 × `EXPORT_PAGE_SIZE` and so on.

```graphql
query ExportObjects<Kind>($limit: Int!, $offset: Int!, $ids: [ID]) {
  <Kind>(
    limit: $limit
    offset: $offset
    ids: $ids              # only for the selection export
    <filters>              # from addFiltersToRequest, as in the list view
    order: { by: [...] }   # only when the user chose a sort, from addOrderByToRequest
  ) {
    edges {
      node {
        id
        display_label
        hfid
        __typename
        <attribute> { value }                                     # per exported attribute
        <one_relationship> { node { id hfid display_label } }      # per cardinality-one column
        <many_relationship> { edges { node { id hfid display_label } } }  # per cardinality-many column
      }
      node_metadata {        # only when the metadata option is on
        created_at
        updated_at
        created_by { display_label }
        updated_by { display_label }
      }
    }
  }
}
```

- `limit` and `offset` are variables, as `dev/knowledge/frontend/entities-structure.md` requires for values that change between requests.
- The filter arguments are written into the query text by `addFiltersToRequest`, as in the list view. The filters stay the same for every page of an export, so the query text is identical from page to page.
- The `include_available` argument is never sent, so the IPAM resolver adds no available rows (FR-004).
- The IPAM lists' top-level `BuiltinIPPrefix` and `BuiltinIPAddress` fields return `node_metadata` as null, so the dialog never asks for it there (FR-017, [research.md](../research.md) R16).

## Permissions

The requests pass through the GraphQL permission checks for the kinds they read, the same checks the list view's requests pass (FR-008). The feature adds no permission and no check of its own.
