import {
  focusManager,
  MutationCache,
  type Query,
  QueryCache,
  QueryClient,
} from "@tanstack/react-query";
import createClient, { type Middleware } from "openapi-fetch";

import { PRIORITY_HEADER, resolvePriority } from "@/shared/api/priority";
import { DEFAULT_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { retryingFetch } from "@/shared/api/rate-limit/retrying-fetch";
import { withShedWording } from "@/shared/api/rate-limit/shed-envelope";
import type { paths } from "@/shared/api/rest/types.generated";
import { INFRAHUB_API_SERVER_URL } from "@/shared/config/config";

import { getAccessToken } from "@/entities/authentication/api/token-storage";
import { redirectToLogin } from "@/entities/authentication/domain/use-cases/redirect-to-login";
import { refreshAccessTokenQueryOptions } from "@/entities/authentication/ui/queries/refresh-access-token.query";
import {
  invalidateResponseFromBeforeChange,
  markOffScreenQueriesStale,
  markQueriesStale,
  markQueriesStaleAfterSchemaChange,
  usesSharedStaleTime,
} from "@/entities/schema/ui/queries/invalidate-queries-except-schema-load";

const markStaleAfterMutation = () => markQueriesStale(queryClient);

/** A user who returns can have changed data elsewhere, such as in a terminal, so the pages on screen use the shorter limit. */
const refetchOnReturn = (query: Query) =>
  usesSharedStaleTime(query) && query.isStaleByTime(DEFAULT_QUERY_STALE_TIME_MS) ? "always" : true;

export const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({
    onSuccess: (_data, query) => {
      markQueriesStaleAfterSchemaChange(queryClient, query);
      invalidateResponseFromBeforeChange(queryClient, query);
    },
  }),
  mutationCache: new MutationCache({
    // Runs before the callbacks of the mutation itself, so that a query they refetch stays fresh.
    onSuccess: markStaleAfterMutation,
    // A request that fails or times out can still have changed data on the server.
    onError: markStaleAfterMutation,
  }),
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: DEFAULT_QUERY_STALE_TIME_MS,
      refetchOnWindowFocus: refetchOnReturn,
      refetchOnReconnect: refetchOnReturn,
    },
  },
});

// The user can have changed data elsewhere, so a page off screen loads its data again on its next use too.
focusManager.subscribe((isFocused) => {
  if (isFocused) markOffScreenQueriesStale(queryClient);
});

export const apiClient = createClient<paths>({
  baseUrl: INFRAHUB_API_SERVER_URL,
  fetch: retryingFetch,
});

// Once the transport has given up retrying, a shed still reaches the caller as
// a 429 envelope. Reword it here, once, so every REST consumer that surfaces
// `errors[0].message` shows the same text as the toast.
const shedWordingMiddleware: Middleware = {
  async onResponse({ response }) {
    return withShedWording(response);
  },
};

// Store cloned requests for retry purposes
const requestClones = new WeakMap<Request, Request>();

export const authMiddleware: Middleware = {
  async onRequest({ request }) {
    // The backend prioritizes by X-Priority under load - UI requests are always high.
    request.headers.set(PRIORITY_HEADER, resolvePriority(request.headers.get(PRIORITY_HEADER)));

    const hadAuth = request.headers.has("Authorization");
    if (hadAuth) return request;

    const accessToken = getAccessToken();
    if (!accessToken) return request;

    request.headers.set("Authorization", `Bearer ${accessToken}`);

    // Store a clone for potential retry to avoid "body already used" error
    // This is necessary because Request bodies can only be consumed once
    requestClones.set(request, request.clone());

    return request;
  },
  async onResponse({ request, response }) {
    if (response.status !== 401) {
      requestClones.delete(request);
      return response;
    }

    const clonedRequest = requestClones.get(request);
    requestClones.delete(request);

    if (!clonedRequest) {
      return response;
    }

    try {
      const newToken = await queryClient.query(refreshAccessTokenQueryOptions());

      clonedRequest.headers.set("Authorization", `Bearer ${newToken.access_token}`);
      return retryingFetch(clonedRequest);
    } catch (error) {
      console.error("Token refresh failed:", error);
      redirectToLogin();
      return response;
    }
  },
};

// Response middlewares run last-registered first, so registering the wording
// first makes it run after the auth replay and cover that response too.
apiClient.use(shedWordingMiddleware);
apiClient.use(authMiddleware);
