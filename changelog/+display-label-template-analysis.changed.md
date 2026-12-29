Reading many nodes whose display label is a Jinja2 template takes less CPU time on the API server, because each process now analyzes a template once instead of once per node.
