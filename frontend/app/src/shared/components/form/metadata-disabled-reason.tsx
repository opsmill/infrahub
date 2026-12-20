import React from "react";
import { useWatch } from "react-hook-form";

import type { FormFieldValue } from "@/shared/components/form/type";

export type MetadataDisabledReasonOf = (
  values: Record<string, FormFieldValue>
) => string | undefined;

const MetadataDisabledReasonContext = React.createContext<string | undefined>(undefined);

interface MetadataDisabledReasonProviderProps {
  reasonOf?: MetadataDisabledReasonOf;
  children: React.ReactNode;
}

export function MetadataDisabledReasonProvider({
  reasonOf,
  children,
}: MetadataDisabledReasonProviderProps) {
  const reason = useWatch<
    Record<string, FormFieldValue>,
    Record<string, FormFieldValue>,
    string | undefined
  >({
    compute: (values) => reasonOf?.(values),
  });

  return <MetadataDisabledReasonContext value={reason}>{children}</MetadataDisabledReasonContext>;
}

export const useMetadataDisabledReason = () => React.use(MetadataDisabledReasonContext);
