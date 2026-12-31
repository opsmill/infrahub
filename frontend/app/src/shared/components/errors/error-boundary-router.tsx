import { useEffect, useState } from "react";
import { useRouteError } from "react-router";

import ErrorFallback from "@/shared/components/errors/error-fallback";
import { InfrahubLoading } from "@/shared/components/loading/infrahub-loading";
import { loadNewVersion } from "@/shared/utils/load-new-version";

export function ErrorBoundaryRouter() {
  const error = useRouteError();
  const [isLoadingNewVersion, setIsLoadingNewVersion] = useState(true);

  // An upgrade removes the files of the previous build, so an open page can fail to load the next one.
  useEffect(() => {
    loadNewVersion().then(setIsLoadingNewVersion);
  }, []);

  if (isLoadingNewVersion) return <InfrahubLoading>Loading...</InfrahubLoading>;

  return <ErrorFallback error={error as Error} onReset={() => window.location.reload()} />;
}
