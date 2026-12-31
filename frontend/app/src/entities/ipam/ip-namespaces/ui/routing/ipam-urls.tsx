import { parseAsString, useQueryStates } from "nuqs";
import React from "react";

import { QSP } from "@/shared/config/qsp";
import { useAppHref } from "@/shared/routing/use-app-href";

const IpamUrlContext = React.createContext<{ namespace: string | null; kind: string | null }>({
  namespace: null,
  kind: null,
});

interface IpamUrlProviderProps {
  children: React.ReactNode;
}

export function IpamUrlProvider({ children }: IpamUrlProviderProps) {
  const [{ namespace, kind }] = useQueryStates({
    [QSP.IPAM_NAMESPACE]: parseAsString,
    [QSP.KIND]: parseAsString,
  });

  // The schema viewer also writes "kind" as an array, which nuqs broadcasts to all subscribers.
  return (
    <IpamUrlContext value={{ namespace, kind: typeof kind === "string" ? kind : null }}>
      {children}
    </IpamUrlContext>
  );
}

export function useIpamHref() {
  const defaults = React.use(IpamUrlContext);
  return useAppHref(defaults);
}

interface IpamNamespaceLink {
  id: string;
  isDefault: boolean;
}

export function useIpamUrls() {
  const href = useIpamHref();

  return {
    namespace: ({ id, isDefault }: IpamNamespaceLink, path = "/ipam") =>
      href(path, { query: { [QSP.IPAM_NAMESPACE]: isDefault ? null : id } }),
  };
}
