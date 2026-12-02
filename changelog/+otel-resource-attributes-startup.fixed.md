Fixed the API server and the task workers failing to start, with tracing turned on, when a value in `OTEL_RESOURCE_ATTRIBUTES` contains `=` or the list has a blank entry such as a trailing comma.
