export const INFRAHUB_GITHUB_URL = "https://github.com/opsmill/infrahub";
export const INFRAHUB_DISCORD_URL = "https://discord.gg/opsmill";

export const INFRAHUB_API_SERVER_URL = import.meta.env.DEV
  ? "http://localhost:8000"
  : window.location.origin.toString();

export const INFRAHUB_DOC_LOCAL = `${INFRAHUB_API_SERVER_URL}/docs`;

export const INFRAHUB_SWAGGER_DOC_URL = `${INFRAHUB_API_SERVER_URL}/api/docs`;

export const CONFIG = {
  GRAPHQL_URL: (branch?: string | null, date?: Date | null) => {
    const url = `${INFRAHUB_API_SERVER_URL}/graphql${branch ? `/${branch}` : ""}`;
    return date ? `${url}?at=${date.toISOString()}` : url;
  },
  SEARCH_URL: (query: string, limit: number = 3) =>
    `${INFRAHUB_API_SERVER_URL}/api/search/docs?query=${encodeURIComponent(query)}&limit=${limit}`,
  DOCS_SEARCH_URL: (query: string) => `${INFRAHUB_DOC_LOCAL}/search?q=${encodeURIComponent(query)}`,
};
