import { parseAsIsoDateTime, useQueryState } from "nuqs";
import React from "react";

import { QSP } from "@/shared/config/qsp";

export const TimeFrameContext = React.createContext<Date | null>(null);

export function useTimeFrameDate() {
  return React.use(TimeFrameContext);
}

export function useTimeFrameQuery() {
  return useQueryState(QSP.DATETIME, parseAsIsoDateTime);
}

export function TimeFrameProvider({ children }: { children: React.ReactNode }) {
  const [date] = useTimeFrameQuery();
  return <TimeFrameContext value={date}>{children}</TimeFrameContext>;
}
