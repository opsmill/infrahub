Fixed the slow creation and update of nodes whose uniqueness constraint lists a field that many nodes share before a more selective one, such as `["ip_namespace", "address__value"]` for IP addresses.
