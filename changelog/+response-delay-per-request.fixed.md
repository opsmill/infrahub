Fixed the delay set with `INFRAHUB_MISC_RESPONSE_DELAY` blocking all requests to the same API server process: each GraphQL request now waits separately.
