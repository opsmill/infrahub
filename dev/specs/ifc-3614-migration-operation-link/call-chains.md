# Call chains: from the operations of a load to the links and the refusal text

**Plan**: [plan.md](plan.md), "How the parts connect" | **Research**: [research.md](research.md)

The diagrams are Mermaid. A Markdown preview that supports Mermaid renders them, for example the
preview of VS Code with a Mermaid extension, or GitHub.

In every diagram:

- a green box is new in this work;
- an orange box exists today and changes;
- a grey box exists today and does not change.

## 1. Where the causes come from and where they go

```mermaid
flowchart LR
    ops["operations of the load"]:::same
    der["derivation records<br/>returned by schema processing"]:::new
    items["migrations and validations<br/>of the schema diff"]:::same
    linker["SchemaCauseLinker.link"]:::new
    mig["each migration<br/>holds its causes"]:::changed
    val["each validation<br/>holds its causes"]:::changed
    flow["migration flow<br/>on a task worker"]:::same
    stored[("edge in Neo4j<br/>operation to migration record<br/>property: cause")]:::new
    gql["GraphQL<br/>operation.migrations"]:::new
    renderer["ValidationRefusalRenderer"]:::new
    text["refusal text of a load<br/>and of a check"]:::changed

    ops --> linker
    der --> linker
    items --> linker
    linker --> mig
    linker --> val
    mig --> flow --> stored --> gql
    val --> renderer --> text

    classDef new fill:#d5f5d5,stroke:#2e7d32,color:#000
    classDef changed fill:#ffe0b2,stroke:#e65100,color:#000
    classDef same fill:#eeeeee,stroke:#616161,color:#000
```

## 2. Building the candidate schema

Used by a schema load, a schema check, the core schema update and a dropdown or enum mutation.

```mermaid
flowchart TD
    entry["SchemaCandidateBuilder.from_schema_root"]:::same
    build["SchemaOperationBuilder.build<br/>returns operations, direct-load schema, diff"]:::same
    apply["SchemaChangeApplier.apply<br/>returns AppliedSchema: processed schema,<br/>records of the rewrite, records of processing"]:::changed
    rewrite["apply the operations<br/>rewrite the path properties<br/>returns records of the rewrite"]:::changed
    processor["SchemaProcessor.process<br/>the processor given to the applier<br/>in its constructor"]:::new
    process["SchemaBranch.process<br/>returns list of SchemaDerivation"]:::changed
    steps["about 12 steps<br/>each returns its records"]:::changed
    compare["SchemaCandidateComparer.differing_kinds"]:::same
    validate["SchemaCandidateBuilder._validate"]:::changed
    diff["branch_schema.diff<br/>branch_schema.validate_update<br/>returns migrations and constraints"]:::same
    link["SchemaCauseLinker.link<br/>operations, validation, derivations"]:::new
    candidate["SchemaCandidate<br/>operations, schema, validation with causes"]:::changed

    entry -->|1| build
    entry -->|2| apply
    apply -->|2a| rewrite
    apply -->|2b| processor
    processor --> process
    process --> steps
    entry -->|3| compare
    entry -->|4| validate
    validate -->|4a| diff
    validate -->|4b| link
    link --> candidate

    classDef new fill:#d5f5d5,stroke:#2e7d32,color:#000
    classDef changed fill:#ffe0b2,stroke:#e65100,color:#000
    classDef same fill:#eeeeee,stroke:#616161,color:#000
```

## 3. A schema load: the refusal, then the stored links

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant API as api/schema.py load_schema
    participant CB as SchemaCandidateBuilder
    participant VW as Validation workflow
    participant RR as ValidationRefusalRenderer (new)
    participant RUN as SchemaChangeApplicationRunner
    participant REC as SchemaChangeRecorder
    participant CO as SchemaUpdateCoordinator
    participant MF as Migration flow (task worker)
    participant REPO as SchemaChangeRepository
    participant DB as Neo4j

    U->>API: POST /api/schema/load
    API->>CB: from_schema_root
    CB-->>API: SchemaCandidate (each item holds its causes)
    API->>VW: constraints (sent without their causes)
    VW-->>API: one response for each validation
    alt a validation has a failing node
        API->>RR: render(responses, constraints, operations)
        RR-->>API: one line for each failed validation, then its messages
        API-->>U: 422 with the refusal text
    else every validation passes
        API->>RUN: run(candidate)
        RUN->>REC: start(operations)
        REC->>DB: schema change, operations by position, application
        RUN->>RUN: warning for each migration with no cause (new)
        RUN->>CO: execute(migrations = candidate.validation.migrations)
        CO->>MF: SchemaApplyMigrationData (each migration carries its causes)
        MF->>MF: MigrationScheduler.schedule gives each migration its position
        MF->>REPO: create_migration_records(application_id, migrations)
        REPO->>DB: SchemaChangeMigrationCreateQuery (changed)<br/>one record for each migration<br/>one edge for each cause
        MF->>MF: run the migrations, set the status of each record
        MF-->>CO: errors, or none
        CO-->>RUN: schema hash
        RUN->>REC: complete
        API-->>U: 200
    end
```

A schema check runs steps 1 to 7 and stores nothing.

## 4. Reading the migrations of an operation

```mermaid
flowchart TD
    q["GraphQL query InfrahubSchemaChange"]:::same
    ops["schema_change_operations_resolver<br/>the value of an operation node gains<br/>the schema change ID and the loaders"]:::changed
    field["operation.migrations with limit and offset<br/>resolver"]:::new
    loader["SchemaChangeLoaders.operation_migrations<br/>key: schema change ID and operation position<br/>one loader for each page of a request"]:::new
    reader["SchemaChangeHistoryReader.list_operation_migrations"]:::new
    query["SchemaOperationMigrationPageQuery<br/>starts from SchemaChange.uuid, which has an index"]:::new
    db[("Neo4j<br/>SchemaChange to operation<br/>operation to migration record, with cause")]:::new
    page["count, and edges<br/>each edge: cause and the existing migration type"]:::new

    q --> ops --> field --> loader --> reader --> query --> db
    query --> page

    classDef new fill:#d5f5d5,stroke:#2e7d32,color:#000
    classDef changed fill:#ffe0b2,stroke:#e65100,color:#000
    classDef same fill:#eeeeee,stroke:#616161,color:#000
```

## 5. Inside the linker, for one item

```mermaid
flowchart TD
    item["one migration or validation<br/>name and schema path"]:::same
    target["target: the value that the item acts on"]:::new
    stated["stated causes<br/>operations that change the target"]:::new
    records["records whose derived value<br/>is the target"]:::new
    sources["for each source of a record"]:::new
    setsrc["operations that set the source<br/>give a derived cause"]:::new
    chain["records that derive the source<br/>are followed in turn<br/>visited values are remembered"]:::new
    merge["merge: an operation found both ways<br/>is kept as stated<br/>order by operation position"]:::new
    causes["causes of the item<br/>empty when nothing explains it"]:::new

    item --> target
    target --> stated --> merge
    target --> records --> sources
    sources --> setsrc --> merge
    sources --> chain --> sources
    merge --> causes

    classDef new fill:#d5f5d5,stroke:#2e7d32,color:#000
    classDef changed fill:#ffe0b2,stroke:#e65100,color:#000
    classDef same fill:#eeeeee,stroke:#616161,color:#000
```
