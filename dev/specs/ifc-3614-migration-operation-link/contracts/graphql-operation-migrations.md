# Contract: the migrations of an operation in the `InfrahubSchemaChange` query

**Spec**: FR-006, FR-008, User Story 1 | **Research**: R9, R10

A user who reviews a schema change reads, under each operation, the migrations that the operation
caused. This contract adds one field to an existing type, and three types for its value. No
existing field changes.

## Additions to the GraphQL schema

```graphql
"""How an operation of a schema change caused a migration."""
enum SchemaChangeMigrationCause {
  """The operation changes the value that the migration acts on, including when schema processing also calculated that value from a value that the operation changes."""
  STATED
  """Schema processing calculated the value that the migration acts on from the value that the operation changes, and the operation does not change that value itself."""
  DERIVED
}

type InfrahubSchemaChangeOperation {
  # existing fields, unchanged: position, operation_type, kind, node_type, section,
  # element_name, property_name, value, previous_value

  """Migrations that the operation caused, in every application of the schema change."""
  migrations(
    """Number of migrations to return. Default 50, maximum 500, minimum 1."""
    limit: Int
    """Number of migrations to skip. Minimum 0."""
    offset: Int
  ): InfrahubSchemaChangeOperationMigrations!
}

"""One page of the migrations that an operation of a schema change caused."""
type InfrahubSchemaChangeOperationMigrations {
  """Number of migrations that the operation caused."""
  count: Int!
  edges: [InfrahubSchemaChangeOperationMigrationEdge!]!
}

type InfrahubSchemaChangeOperationMigrationEdge {
  """How the operation caused the migration."""
  cause: SchemaChangeMigrationCause!
  node: InfrahubSchemaChangeMigration!
}
```

`InfrahubSchemaChangeMigration` is the existing type, with the fields it has under an application.

## Behavior

- **Order**: by the `at` of the application of each migration, then the ID of the application,
  then the `position` of the migration. A schema change has one application today.
- **Every application in one list**: the field lists the migrations of every application of the
  schema change, and nothing in a migration of the list names its application. The shape for a
  schema change with several applications is left to IFC-3623 (decision of the owner, research
  R10).
- **Paging**: `limit` and `offset` follow the rules of the migrations of an application. A limit
  below 1 or above 500, or an offset below 0, returns the validation error that the other nested
  fields return.
- **`count`**: the number of migrations of the operation on all pages. The count and the page read
  the same links: those whose migration record hangs from an application. A request that selects
  only `count` runs the same query as one that selects `edges`.
- **An operation that caused no migration**: `count` is 0 and `edges` is empty. This is the result
  for every operation of a dropdown or enum mutation, and for an operation such as a change of
  `label`.
- **A migration with no recorded cause**: it is listed under its application, by the existing
  `migrations` field of an application, and under no operation. The query gives it no mark
  (FR-004, decision of the owner of 2026-12-01).
- **One migration under two operations**: it is an edge of each, with the `cause` of each
  (FR-006).
- **An operation that both states and derives a migration**: one edge, with the cause `STATED`.
- **A failed load**: the migrations keep their links. The `status` of each migration is the one
  the application lists.
- **Authorization**: the field needs what the `InfrahubSchemaChange` query needs, a logged-in
  account. It adds no permission.
- **Queries to the database**: one for each page of a request, for all the operations of all the
  schema changes on the history page that ask for that page.

## Example

A branch where `InfraDevice` has the attribute `serial`. A user loads a file that sets
`unique: true` on `serial`.

```graphql
query {
  InfrahubSchemaChange {
    edges {
      node {
        operations {
          edges {
            node {
              position
              kind
              element_name
              property_name
              migrations {
                count
                edges {
                  cause
                  node { migration_name path status }
                }
              }
            }
          }
        }
      }
    }
  }
}
```

```json
{
  "position": 0,
  "kind": "InfraDevice",
  "element_name": "serial",
  "property_name": "unique",
  "migrations": {
    "count": 2,
    "edges": [
      {
        "cause": "STATED",
        "node": {
          "migration_name": "attribute.unique.update",
          "path": "schema/InfraDevice/serial/unique",
          "status": "APPLIED"
        }
      },
      {
        "cause": "DERIVED",
        "node": {
          "migration_name": "node.uniqueness_constraints.update",
          "path": "schema/InfraDevice/uniqueness_constraints",
          "status": "APPLIED"
        }
      }
    ]
  }
}
```

The text of `path` is the one that `core/path.py::SchemaPath.get_path` gives today.

## Generated files that this contract changes

- `schema/schema.graphql`: `uv run invoke schema.generate-graphqlschema`.
- `frontend/app/src/shared/api/graphql/generated/`: `cd frontend/app && pnpm codegen` (`types.ts`)
  and `pnpm codegen:graphql` (`graphql-env.d.ts` and `graphql-cache.d.ts`).
