import type { QueryClient } from "@tanstack/react-query";

// The submission can outlive its button, but signing out removes it from the mutation cache.
export function isCurrentBranchAction(client: QueryClient, variables: object) {
  return client
    .getMutationCache()
    .getAll()
    .some((mutation) => mutation.state.variables === variables);
}
