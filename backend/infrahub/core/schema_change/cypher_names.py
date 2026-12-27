from infrahub.core.schema_change.enums import SchemaChangeEdgeType, SchemaChangeRecordLabel

CYPHER_NAMES = {
    "schema_change_label": SchemaChangeRecordLabel.SCHEMA_CHANGE.value,
    "operation_label": SchemaChangeRecordLabel.OPERATION.value,
    "application_label": SchemaChangeRecordLabel.APPLICATION.value,
    "step_label": SchemaChangeRecordLabel.STEP.value,
    "migration_label": SchemaChangeRecordLabel.MIGRATION.value,
    "validation_label": SchemaChangeRecordLabel.VALIDATION.value,
    "impact_label": SchemaChangeRecordLabel.IMPACT.value,
    "has_operation": SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value,
    "has_parent": SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value,
    "schema_change_has_step": SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_STEP.value,
    "application_has_step": SchemaChangeEdgeType.SCHEMA_APPLICATION_HAS_STEP.value,
    "impact_has_step": SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_STEP.value,
    "impact_has_validation": SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_VALIDATION.value,
    "impact_has_schema_change": SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_SCHEMA_CHANGE.value,
    "step_has_migration": SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value,
    "step_has_validation": SchemaChangeEdgeType.SCHEMA_STEP_HAS_VALIDATION.value,
    "application_has_schema_change": SchemaChangeEdgeType.SCHEMA_APPLICATION_HAS_SCHEMA_CHANGE.value,
    "application_has_validation": SchemaChangeEdgeType.SCHEMA_APPLICATION_HAS_VALIDATION.value,
    "caused_migration": SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value,
    "caused_validation": SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_VALIDATION.value,
}
"""The labels and edge types that the schema change queries write into their text; none of them comes from user input."""
