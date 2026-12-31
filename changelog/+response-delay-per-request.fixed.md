`INFRAHUB_MISC_RESPONSE_DELAY` now delays each GraphQL request on its own. Before, the delay stopped the whole API server process, so all other requests to that process waited too.
