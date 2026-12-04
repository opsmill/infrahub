The GraphQL `InfrahubTask` query now rejects a `limit` greater than 200 with the error "limit cannot be greater than 200". Before, such a request failed with a server error from the task manager.
