import { parseAsIsoDateTime } from "nuqs";
import React from "react";

import { QSP } from "@/shared/config/qsp";
import { useSelectionQuery } from "@/shared/routing/navigation";

interface TimeFrame {
  date: Date;
  value: string;
}

export const TimeFrameContext = React.createContext<TimeFrame | null>(null);

export function useTimeFrameDate() {
  return React.use(TimeFrameContext)?.date ?? null;
}

export function useTimeFrameQuery() {
  const [value, select] = useSelectionQuery(QSP.DATETIME);
  const date = value && parseAsIsoDateTime.parse(value);
  // A shared link can specify a finer resolution than a JavaScript Date.
  const frame = value && date ? { date, value } : null;
  const setDate = (next: Date | null) => select(next?.toISOString() ?? null);
  return [frame, setDate] as const;
}

interface TimeFrameProviderProps {
  children: React.ReactNode;
}

export function TimeFrameProvider({ children }: TimeFrameProviderProps) {
  const [frame] = useTimeFrameQuery();
  return <TimeFrameContext value={frame}>{children}</TimeFrameContext>;
}
