PROCESS_JINJA2_AUTOMATION_NAME_PREFIX = "Computed-attribute-process-jinja2"
PROCESS_PYTHON_AUTOMATION_NAME_PREFIX = "Computed-attribute-process-python"

PROCESS_AUTOMATION_NAME_PREFIX = "Computed-attribute-process"
QUERY_AUTOMATION_NAME_PREFIX = "Computed-attribute-query"

PROCESS_AUTOMATION_NAME = "{prefix}::{scope}::{identifier}"
QUERY_AUTOMATION_NAME = QUERY_AUTOMATION_NAME_PREFIX + "::{scope}::{identifier}"

VALID_KINDS = ["Text", "URL"]

# A Jinja2 template always renders a string, so only a Python transform can produce a non-string value.
PYTHON_TRANSFORM_VALUE_TYPES: dict[str, type] = {"Text": str, "URL": str, "Boolean": bool, "Checkbox": bool}
VALID_PYTHON_TRANSFORM_KINDS = list(PYTHON_TRANSFORM_VALUE_TYPES)
