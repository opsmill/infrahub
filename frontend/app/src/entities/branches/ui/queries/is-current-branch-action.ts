import type { QueryClient } from "@tanstack/react-query";

// Signing out clears the mutation cache, but a pending request still calls onSuccess.
// The original variables identify this submission even after the button unmounts.
export function isCurrentBranchAction(client: QueryClient, variables: object) {
  return client
    .getMutationCache()
    .getAll()
    .some((mutation) => mutation.state.variables === variables);
}
